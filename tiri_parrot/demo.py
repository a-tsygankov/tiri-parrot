"""Run a deterministic example, with no sockets or hardware dependencies."""
from .core import Mode, Observation, Simulator

def main():
    sim = Simulator(Mode.RUNAWAY, 0.0)
    for t, distance in [(0.0, 1.8), (0.5, 1.7), (4.0, 1.3), (4.2, 0.7), (5.0, 1.5)]:
        intent = sim.tick(Observation(t, t, distance, True))
        print(f"{t:4.1f}s distance={distance:.1f}m speed={intent.speed_mps:.2f}m/s {intent.reason}")

if __name__ == "__main__":
    main()
