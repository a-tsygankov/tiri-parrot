"""The real robot's camera as a picture source for the live simulator. Standard library only.

Opens the same discovery and ARNetwork session as `video record --live` and hands every
complete picture to LiveSim.submit(..., "robot"). The robot has to be switched on and this
computer on its Wi-Fi. Nothing is contacted before start() is called.

It cannot drive: CameraLink.send lets through only answers to pings and events, stream
acknowledgments and MediaStreaming.VideoEnable, and refuses every other frame.
"""
import socket
import threading
import time

from . import arstream, diagnostics
from .bench import ACK, DATA, EVENT_BUFFER, HEADER, PONG_BUFFER
from .video import UdpVideoLink

ROBOT = "192.168.2.1"  # the robot's own access point; seen on the owner's robot on 2026-12-12
# Always the same port: a robot that was not told about the end of the last session may go
# on sending to the port it learned first (docs/JOURNAL.md, first robot session).
RECEIVE_PORT = 43210
SILENCE_S = 3.0  # no datagram for this long: the connection is lost
RETRY_S = 3.0
ENABLE_PERIOD_S = 1.0  # asks for the pictures again this often until they come
POLL_S = 0.005


class NotOnRobotWifi(OSError):
    pass


def own_address(robot):
    """This computer's address on the robot's network. A UDP connect sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect((robot, 9))
            own = probe.getsockname()[0]
        except OSError:
            own = ""
    if own.rpartition(".")[0] != robot.rpartition(".")[0] or own == robot:
        raise NotOnRobotWifi("This laptop is not on the robot's Wi-Fi.")
    return own


def free_port(bind, wanted=RECEIVE_PORT):
    """`wanted`, or 0 (any) when another program has it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((bind, wanted))
        except OSError:
            return 0
    return wanted


class CameraLink(UdpVideoLink):
    def send(self, frame):
        kind, channel, _seq, size = HEADER.unpack_from(frame)
        payload = frame[HEADER.size:]
        if size != len(frame) or not (
                (kind, channel) in ((DATA, PONG_BUFFER), (ACK, EVENT_BUFFER + 128), (DATA, arstream.VIDEO_ACK_BUFFER))
                or ((kind, channel) == (arstream.DATA_WITH_ACK, arstream.COMMAND_ACK_BUFFER)
                    and payload[:4] == arstream.VIDEO_ENABLE_ID)):
            raise ValueError("the camera link sends no commands")
        super().send(frame)


class RobotCamera:
    """Keeps one camera connection alive in its own thread, from start() to stop()."""

    def __init__(self, sim, robot=ROBOT, bind=None, *, discovery_port=44444, allow_loopback=False,
                 silence_s=SILENCE_S, retry_s=RETRY_S):
        if not allow_loopback:
            robot = diagnostics.endpoint(robot)
            bind = None if bind is None else diagnostics.endpoint(bind)
        self.sim, self.robot, self.bind = sim, robot, bind
        self.discovery_port, self.allow_loopback = discovery_port, allow_loopback
        self.silence_s, self.retry_s = silence_s, retry_s
        self.lock = threading.RLock()  # taken before the simulator's lock, never after it
        self.stopping = None  # Event of the running thread
        self.thread = None
        self.status = self._status("off")

    @staticmethod
    def _status(state, problem=None, battery=None, pictures=0, incomplete=0):
        """state: off, connecting, waiting (connected, no picture yet), live or lost (tries again)."""
        return {"state": state, "problem": problem, "battery": battery, "pictures": pictures, "incomplete": incomplete}

    def state(self):
        return dict(self.status, address=self.robot)

    def start(self):
        with self.lock:
            self.sim.configure({"source": "robot"})  # refuses while a recording is replayed
            if self.stopping is not None:
                return
            if self.thread is not None:
                self.thread.join(0.5)  # give the port back
            self.stopping, self.status = threading.Event(), self._status("connecting")
            self.thread = threading.Thread(target=self._run, args=(self.stopping,), daemon=True)
            self.thread.start()

    def stop(self, only=None):
        """only: the Event of the connection meant, so that a newer one is left alone."""
        with self.lock:
            if self.stopping is None or (only is not None and only is not self.stopping):
                return
            self.stopping.set()
            self.stopping, self.status = None, self._status("off")
        self._event("robot camera disconnected")

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join(1)

    def _event(self, text):
        with self.sim.cond:
            self.sim.event("robot-camera", text)

    def _set(self, stopping, *status):
        """Publish a status, unless this thread was told to stop meanwhile. Returns whether it goes on."""
        with self.lock:
            if self.stopping is stopping:
                self.status = self._status(*status)
                return True
            return False

    def _run(self, stopping):
        told = None
        while not self._over(stopping):
            link = None
            try:
                bind = self.bind or own_address(self.robot)
                link = CameraLink(self.robot, bind, self.discovery_port, allow_loopback=self.allow_loopback,
                                  receive_port=free_port(bind), on_frame=self._take)
                told = None
                problem = self._watch(link, stopping)
            except NotOnRobotWifi as exc:
                problem = str(exc)
            except TimeoutError:
                problem = "The robot does not answer. Is it switched on?"
            except ValueError:  # its answer to discovery
                problem = "The robot refused the connection. Another phone or program may be using it."
            except OSError as exc:
                problem = f"No connection to the robot ({exc.strerror or type(exc).__name__})."
            finally:
                if link is not None:
                    link.close()
            if problem is None or not self._set(stopping, "lost", problem):
                return
            if problem != told:  # once, not at every try
                self._event(problem)
                told = problem
            stopping.wait(self.retry_s)

    def _over(self, stopping):
        """Stopped, or another camera was chosen on the page."""
        if self.sim.settings["source"] != "robot":
            self.stop(stopping)
        return stopping.is_set()

    def _take(self, frame):
        self.sim.submit(frame.jpeg, "robot", frame.captured_at)

    def _watch(self, link, stopping):
        """Take pictures until stopped (None) or until the connection is lost (what happened)."""
        began = asked = last_picture = time.monotonic()
        link.enable_stream(True)
        self._event("robot camera connected")
        seen, live = 0, False
        while not self._over(stopping):
            link.poll()
            now = time.monotonic()
            if now - (link.last_seen or began) > self.silence_s:
                return "The robot went silent. Trying again."
            if link.frames_received != seen:
                seen, last_picture = link.frames_received, now
                if not live:
                    self._event("first picture from the robot")
                live = True
            elif now - last_picture > self.silence_s:
                live = False
            if not live and now - asked >= ENABLE_PERIOD_S:
                link.enable_stream(True)
                asked = now
            problem = None if live or now - last_picture < self.silence_s else \
                "The robot is connected but sends no pictures."
            stats = link.assembler.stats
            self._set(stopping, "live" if live else "waiting", problem, link.battery_percent, seen,
                      stats.frames_incomplete + stats.invalid_jpeg)
            stopping.wait(POLL_S)
        return None
