# Tiri-Parrot

Supervised interactive prey-like play for Tiri using the original Parrot Jumping Sumo. Start with simulation, then bench-test stock firmware over isolated Wi-Fi. No live motor control until hardware safety gates pass.

## Start here
- [Agent instructions](AGENTS.md)
- [Gameplay scenarios](docs/SCENARIOS.md)
- [Architecture and hardware plan](docs/ARCHITECTURE.md)
- [Handoff](docs/HANDOFF.md)
- [Development journal](docs/JOURNAL.md)
- [Control app spec and API](docs/CONTROL-APP.md)

## Simulator (Python 3.11+; no dependencies)

```sh
python -m unittest discover -s tests -v
python -m tiri_parrot.demo
```

GitHub Actions runs both commands on Linux and Windows for every pull request (see `.github/workflows/ci.yml`). The simulator produces intentions only. For read-only connectivity, telemetry and camera checks, run `python -m tiri_parrot.diagnostics` (offline by default). The explicit bench options are documented in [Architecture](docs/ARCHITECTURE.md). No pet-facing safety certification is implied.

M2 bench tooling: `python -m tiri_parrot.bench` and `python -m tiri_parrot.stop_harness` run against a simulated robot by default. Live use is opt-in and limited to tiny pulses with the robot on a stand; see [Architecture](docs/ARCHITECTURE.md#m2-bench-driver-simulation-verified-only).

Prey play logic (simulation only): `python -m tiri_parrot.play_sim --all --check` runs the seeded behavior state machine behind the safety gate through every scripted scenario. See [PLAY.md](docs/PLAY.md) for states, the cat-perception input contract and the decision JSON.

Camera stream and cat observations: `python -m tiri_parrot.video` runs an offline synthetic stream through reassembly and the cat estimator. Optional pixel detectors need `requirements-vision.txt`; see [VIDEO.md](docs/VIDEO.md).

M3 control app (simulation only): `cd ui && npm ci && npm run build`, then `python -m tiri_parrot.control_server --video demo` and open the printed URL. A big STOP, hold-to-play deadman, live safety, the prey play state with catch and rearm, battery, and a video panel (a synthetic clip with `--video demo`). Spec and API contract: [CONTROL-APP.md](docs/CONTROL-APP.md). To run it on the Home Assistant box (systemd service or container): [DEPLOY-HA.md](docs/DEPLOY-HA.md). It works on phones and installs as an app over HTTPS (Caddy front on the HA box, see DEPLOY-HA.md). Bench day with the robot from the HA box: [BENCH-DAY.md](docs/BENCH-DAY.md).

Live simulator (real camera, virtual robot): `powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1`. Point a laptop camera or an iPhone at the cat and watch recognition, decisions and the safety gate. How to use it, with screenshots: [SIM-GUIDE.md](docs/SIM-GUIDE.md). Design notes: [LIVE-SIM.md](docs/LIVE-SIM.md).

Audio research and extension: [AUDIO.md](docs/AUDIO.md). Cat-tuned prey sounds (offline): `python -m tiri_parrot.sounds --out local/sounds` writes quiet procedural WAVs, and `python -m tiri_parrot.sound_cues` shows which play states trigger them. Routes and recommendation: [SOUND-PLAN.md](docs/SOUND-PLAN.md).
