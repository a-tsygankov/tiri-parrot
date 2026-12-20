"""Stop-latency harness for the M2 bench driver. Simulation by default.

Each case commands a tiny forward speed, injects one fault, and reports when
the robot applied zero again:

- explicit-stop: the driver sends its stop frames;
- link-drop: all radio traffic is lost in both directions;
- process-kill: the driving process is killed without sending anything more.

Modes:
- default: FakeSumo in virtual time, deterministic, under two watchdog
  hypotheses (0.3 s and none);
- --loopback: FakeSumo behind real sockets on 127.0.0.1 with a real child
  process that is really killed;
- --live-process-kill: the real robot on a stand. The kill is real; after the
  observation window a fresh zero-only session reads reported motor speed and
  then sends zero commands. Requires explicit flags and a typed confirmation.

Fake-robot results describe the harness and the hypothesis, not the robot.
STOP_BUDGET_SECONDS is illustrative, not a hardware-approved limit.
"""
import argparse
import json
import multiprocessing
import time

from .bench import (COMMAND_PERIOD, CONFIRMATION, MAX_SPEED_PERCENT, ZERO, BenchDriver, BenchGate, UdpLink,
                    WheelCommand, _percent)
from .fake_robot import FakeSumo, LoopbackSumo, SimLink, VirtualClock

CASES = ("explicit-stop", "link-drop", "process-kill")
STOP_BUDGET_SECONDS = 0.5
WATCHDOG_HYPOTHESES = (0.3, None)


def _result(case, evidence, robot, fault, moving, host_reason=None):
    zero_at = robot.zero_applied_after(fault)
    last_command_at = robot.last_command_at
    latency = None if zero_at is None else round(zero_at - fault + robot.spin_down_seconds, 3)
    cause = next((c for at, s, t, c in robot.transitions if zero_at is not None and at == zero_at and not s and not t), None)
    return {"case": case, "evidence": evidence, "watchdog_hypothesis_s": robot.watchdog_seconds,
            "moving_at_fault": moving,
            "last_command_after_fault_s": None if last_command_at is None else round(last_command_at - fault, 3),
            "stop_cause": cause, "stop_latency_s": latency,
            "within_budget": latency is not None and latency <= STOP_BUDGET_SECONDS,
            "host_latch_reason": host_reason}


def simulate(case, *, watchdog_seconds=0.5, spin_down_seconds=0.1, fault_at=0.3, horizon=5.0,
             speed=MAX_SPEED_PERCENT):
    if case not in CASES:
        raise ValueError(case)
    clock = VirtualClock()
    robot = FakeSumo(watchdog_seconds=watchdog_seconds, spin_down_seconds=spin_down_seconds)
    link = SimLink(robot, clock)
    driver = BenchDriver(BenchGate(clock(), allow_motion=True, wheels_off_floor=True), link, clock)
    if not driver.wait_ready(sleep=clock.sleep):
        raise RuntimeError("fake robot never became ready")
    command = WheelCommand(speed, 0)
    fault_time = clock() + fault_at
    while clock() < fault_time:
        driver.tick(command, wheels_off_floor=True)
        clock.sleep(COMMAND_PERIOD)
    fault = clock()
    robot.advance(fault)
    moving = robot.moving
    if case == "explicit-stop":
        driver.stop("operator-stop")
    elif case == "link-drop":
        link.dropped = True
    while clock() < fault + horizon:
        if case != "process-kill":
            driver.tick(command, wheels_off_floor=True)
        clock.sleep(COMMAND_PERIOD)
    robot.advance(clock())
    return _result(case, "simulation", robot, fault, moving,
                   None if case == "process-kill" else driver.gate.arbiter.reason)


def _child_drive(robot, bind, discovery_port, allow_loopback, speed, motion_started, stop_requested):
    """Driving process: tiny motion until killed, stopped, or latched by the gate."""
    link = UdpLink(robot, bind, discovery_port, allow_loopback=allow_loopback)
    driver = BenchDriver(BenchGate(time.monotonic(), allow_motion=True, wheels_off_floor=True), link)
    try:
        if not driver.wait_ready():
            return
        command = WheelCommand(speed, 0)
        while not driver.gate.latched and not stop_requested.is_set():
            sent, _reason = driver.tick(command, wheels_off_floor=True)
            if sent.speed:
                motion_started.set()
            time.sleep(COMMAND_PERIOD)
    finally:
        driver.stop("operator-stop" if stop_requested.is_set() else "child-exit")
        link.close()


def _spawn(robot, bind, port, allow_loopback, speed):
    ctx = multiprocessing.get_context("spawn")
    started, stop = ctx.Event(), ctx.Event()
    proc = ctx.Process(target=_child_drive, args=(robot, bind, port, allow_loopback, speed, started, stop),
                       daemon=True)
    proc.start()
    return proc, started, stop


def loopback(case, *, watchdog_seconds=0.5, spin_down_seconds=0.1, fault_after=0.15, horizon=1.5, speed=5):
    if case not in CASES:
        raise ValueError(case)
    sumo = LoopbackSumo(watchdog_seconds=watchdog_seconds, spin_down_seconds=spin_down_seconds)
    proc = None
    try:
        proc, started, stop = _spawn("127.0.0.1", "127.0.0.1", sumo.discovery_port, True, speed)
        if not started.wait(20):
            raise RuntimeError("driving process never commanded motion")
        time.sleep(fault_after)
        fault = time.monotonic()
        with sumo.lock:
            sumo.robot.advance(fault)
            moving = sumo.robot.moving
        if case == "process-kill":
            proc.kill()
        elif case == "link-drop":
            sumo.drop.set()
        else:
            stop.set()
        time.sleep(horizon)
    finally:
        if proc is not None:
            if proc.is_alive():
                proc.kill()
            proc.join(5)
        sumo.close()
    sumo.robot.advance(time.monotonic())
    result = _result(case, "loopback", sumo.robot, fault, moving)
    if proc is not None:
        result["child_exitcode"] = proc.exitcode
    return result


def live_process_kill(robot, bind, *, speed, fault_after=0.2, observe_seconds=3.0):
    """Kill a real driving process mid-pulse, then read motor state and send zero."""
    proc, started, _stop = _spawn(robot, bind, 44444, False, speed)
    report = {"case": "process-kill", "evidence": "live", "speed_percent": speed}
    try:
        if not started.wait(10):
            report["error"] = "no-motion-started"
            return report
        time.sleep(fault_after)
        killed_at = time.monotonic()
        proc.kill()
        proc.join(5)
        report["kill_after_motion_s"] = fault_after
        time.sleep(observe_seconds)
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(5)
    try:
        link = UdpLink(robot, bind)
    except (OSError, ValueError) as exc:
        report["recovery_error"] = type(exc).__name__
        return report
    try:
        driver = BenchDriver(BenchGate(time.monotonic()), link)
        report["recovery_ready"] = driver.wait_ready()
        report["recovery_after_kill_s"] = round(time.monotonic() - killed_at, 3)
        report["motor_speed_before_recovery_zero"] = link.motor_speed
        for _ in range(int(1.0 / COMMAND_PERIOD)):
            driver.tick(ZERO)
            time.sleep(COMMAND_PERIOD)
        driver.stop("recovery-complete")
        link.poll()
        report["motor_speed_after_recovery_zero"] = link.motor_speed
        report["real_speed_cm_s_after_recovery_zero"] = link.real_speed_cm_s
        report["recovery_evidence"] = link.evidence()
    finally:
        link.close()
    return report


def main(argv=None, *, input_fn=input):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--loopback", action="store_true", help="real sockets and process kill on 127.0.0.1")
    parser.add_argument("--live-process-kill", action="store_true", help="kill a real driving process (robot on stand)")
    parser.add_argument("--robot")
    parser.add_argument("--bind")
    parser.add_argument("--wheels-off-floor", action="store_true")
    parser.add_argument("--speed", type=_percent, default=5)
    parser.add_argument("--observe-seconds", type=float, choices=(1.0, 2.0, 3.0, 5.0), default=3.0)
    args = parser.parse_args(argv)
    if args.live_process_kill:
        if not (args.robot and args.bind and args.wheels_off_floor):
            parser.error("--live-process-kill requires --robot, --bind and --wheels-off-floor")
        if input_fn(f"Robot on a stand, wheels clear, cat absent? Type {CONFIRMATION}: ").strip() != CONFIRMATION:
            print(json.dumps({"mode": "live", "error": "not-confirmed"}))
            return 1
        print(json.dumps(live_process_kill(args.robot, args.bind, speed=args.speed,
                                           observe_seconds=args.observe_seconds), sort_keys=True))
        return 0
    run = loopback if args.loopback else simulate
    for watchdog in WATCHDOG_HYPOTHESES:
        for case in CASES:
            print(json.dumps(run(case, watchdog_seconds=watchdog), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
