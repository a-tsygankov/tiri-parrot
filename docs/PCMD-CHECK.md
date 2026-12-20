# Why the wheels did not move (firmware 1.0.101): offline check

Bench session 2026-12-12 19:40 UTC (see [JOURNAL.md](JOURNAL.md)): settings and state reads worked, PCMD was sent (12 nonzero frames at 5 % in 0.3 s pulses, then zero), the wheels never moved and no `PilotingState.SpeedChanged` arrived. This note checks the PCMD path offline, 2026-12-20, with no robot contact.

## Sources compared

| Source | Revision | License |
|---|---|---|
| Parrot arsdk-xml `xml/jpsumo.xml` (removed from later revisions) | `acbd609ba4af0534b39a486c93e06c5c05b3b976` (2021-05-18) | BSD-3-Clause |
| Parrot libARNetwork `Sources/ARNETWORK_Receiver.c`, `ARNETWORK_IOBuffer.c` | `2acc72543820e573dbd73fdbe020f4101335d5b2` (2017-10-23) | BSD-3-Clause |
| forgeByAcision/node-sumo `lib/sumo.js` (a working Jumping Sumo controller) | `501f072e56ca5d68345f6751c2f60897b63947d7` (2015-07-09) | MIT |

Read only; no code was copied. All three are newer than or unrelated to firmware 1.0.101, so they show the protocol, not this firmware's behavior.

## What matches

| Item | `tiri_parrot.bench` | Reference | Match |
|---|---|---|---|
| Frame header | type u8, buffer u8, seq u8, size u32 LE | same (node-sumo, libARNetwork) | yes |
| Buffer | DATA (2) on controller buffer 10 | jpsumo.xml PCMD `buffer="NON_ACK"`; node-sumo buffer 10 | yes |
| Command id | `03 00 0000` (project 3, class 0, cmd 0 LE u16) | jpsumo.xml Piloting id 0, PCMD id 0 | yes |
| Arguments | flag u8 (1 when nonzero), speed i8, turn i8 | jpsumo.xml same order and types | yes |
| Sequence | starts at 0, +1 per frame | libARNetwork accepts any first frame, then newer ones (frames more than 10 behind wrap) | yes |
| Pings and event acks | pong on buffer 1, ack on 126+128 | node-sumo and libARNetwork same | yes |
| State request | Common.Common.AllStates with ack on buffer 11 | node-sumo sends AllStates (on buffer 10) after connecting | yes (robot answered) |

## What differs

1. **Speed and duration.** 5 % in 0.3 s pulses. node-sumo's examples drive at 50. A small DC gear motor with a load and spin-up time very likely does not turn at 5 % of full command in 0.3 s. This is the most likely cause, but it is a hypothesis until a stronger pulse is tried.
2. **Rate.** 20 Hz (`COMMAND_PERIOD` 0.05 s) here, 40 Hz in node-sumo. A 50 ms gap is well inside what a NON_ACK piloting stream usually tolerates; unlikely to block motion on its own.
3. **No SpeedChanged.** jpsumo.xml defines `SpeedChanged` (speed i8, realSpeed i16), but nothing says firmware 1.0.101 sends it. Its absence does not prove the robot ignored PCMD.
4. **Posture state unknown.** The robot reports `PostureChanged` (standing, jumper, kicker, stuck, unknown) and `AlertStateChanged` (none, critical_battery, low_battery). Neither was logged in the session. A `stuck` posture or a battery alert could explain refusing to drive.

## Change made

`RobotLink` now records, read only, every command id the robot sends (`received_commands`, bounded to 64 kinds), the last posture event (`posture_last`) and the last alert (`alert_last`). `python -m tiri_parrot.bench --live` reports them, and `stop_harness --live-process-kill` adds them as `recovery_evidence`. Nothing new is sent to the robot. Python package 0.3.0.

## Next bench run (owner present, robot on a stand)

1. Zero-only run: `python -m tiri_parrot.bench --live --bind 192.168.2.2 --robot 192.168.2.1`. Read `posture_last`, `alert_last` and `received_commands` (does `3.1.2` SpeedChanged appear at all?).
2. If posture is not `stuck` and no alert: one pulse at the existing ceiling, `--speed 10 --pulse 0.5`.
3. If the wheels still do not move at 10 %/0.5 s, the next step is a higher stand-only ceiling (for example 25 % for 0.5 s). Raising `MAX_SPEED_PERCENT` changes a safety limit, so it needs Andrey's explicit approval first; it is not changed here.
