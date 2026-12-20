# Control app with the real robot on a stand (bench mode)

`--robot bench` connects the control server to a real Jumping Sumo and sends it the play gate's commands, so the phone app, hold-to-play, STOP and every latched stop can be tested end to end on the real wheels. The cat stays simulated, and the simulator faults (cat near, cat hidden, link loss and so on) still work, so stop paths can be triggered on purpose. It is off by default and is for a robot **on a stand with its wheels in the air and no cat in the room**. It is not a pet-safety control and has no hardware approval.

## Run it

Owner present. Robot charged, on a stand, wheels clear; other controller apps closed; robot network on the second adapter only (see [BENCH-WINDOWS.md](BENCH-WINDOWS.md) or [BENCH-DAY.md](BENCH-DAY.md)).

```sh
python -m tiri_parrot.control_server --robot bench --wheels-off-floor \
  --robot-ip 192.168.2.1 --robot-bind 192.168.2.2
```

Open the printed link. The header badge says `BENCH ROBOT · WHEELS UP · SIMULATED CAT`, `/api/v1/health` and the status report `source: "robot-bench"`, and the Robot card shows the real link and battery. Bench mode is taken only from command-line flags, never from `TIRI_*` environment variables, so the installed service cannot start in it by accident.

## What limits apply

Every frame goes through `bench.BenchDriver` (the same gate as `python -m tiri_parrot.bench`), on top of the play gate:

- At most `bench.MAX_SPEED_PERCENT` (10 %) of the robot's range; turn is always zero. Play speeds are converted assuming 2.0 m/s full speed (Parrot's ~7 km/h, not measured), so the play ceiling of 0.15 m/s is about 8 %.
- Bursts are cut after 0.4 s: the bridge sends zero until the play logic itself returns to zero, which keeps every pulse under the bench gate's 0.5 s limit.
- The bench gate latches, and the session stops with a `robot-gate-…` reason, on a released hold, robot link silent for more than 1 s, robot battery under 30 % or unknown, or 60 s of armed time per session.
- Arming is refused while the robot link is down or its battery is low.
- STOP, End, a released hold and server shutdown send three zero frames at once, not at the next tick. Every 50 ms tick sends exactly one frame, zero whenever no session is running.

## What it can show

- Does PCMD move the wheels at these limits on firmware 1.0.101? (See [PCMD-CHECK.md](PCMD-CHECK.md).)
- How fast the wheels stop after STOP, after letting go of hold-to-play, and after link loss (watch, or film the stand).
- Whether the robot sends `SpeedChanged` (the Robot card's measured speed stays empty if not).

Record what was seen in [JOURNAL.md](JOURNAL.md). Raising any limit needs Andrey's approval. Tests: `tests/test_robot_bridge.py` (fake robot in virtual time and over real UDP on 127.0.0.1).
