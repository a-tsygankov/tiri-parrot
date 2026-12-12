"""Camera stream capture, recording and cat analysis. Offline by default; never sends motion.

    python -m tiri_parrot.video                       # simulate: synthetic cat, lossy stream, observations
    python -m tiri_parrot.video analyze CLIP --labels labels.jsonl
    python -m tiri_parrot.video analyze CLIP --detector yolox    # needs requirements-vision.txt
    python -m tiri_parrot.video fetch-model                       # YOLOX-Nano weights into local/models
    python -m tiri_parrot.video record --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 10

`record --live` opens the same discovery and ARNetwork session as the bench
tools, answers pings, acknowledges events and stream fragments, and writes
complete JPEGs to a clip under local/recordings. It sends no PCMD or any other
piloting command. With `--enable-stream` it also sends MediaStreaming.VideoEnable(1),
which only switches the camera stream on. Live use is for a supervised bench
session with the robot on a stand; a quiet window (zero frames) is inconclusive.
"""
import argparse
import json
import sys
import time

from . import arstream, diagnostics
from .arstream import FrameAssembler
from .bench import ACK, EVENT_BUFFER, HEADER, NAV_BUFFER, UdpLink
from .recording import ClipWriter, default_clip_dir, read_frames
from .vision import AnnotationDetector, CameraModel, CatEstimator, analyze


class VideoMixin:
    """Adds ARStream reassembly, stream acks and VideoEnable to a bench RobotLink."""

    def _video_init(self, on_frame=None, assembler=None):
        self.assembler = assembler or FrameAssembler(clock=self.clock)
        self.on_frame = on_frame
        self.camera_state = None
        self.frames_received = 0
        self._video_ack_seq = 0
        self._command_seq = 1  # diagnostics.STATE_REQUEST used sequence 0 on buffer 11
        self.enable_acked = None

    def handle(self, packet, now):
        super().handle(packet, now)
        for kind, channel, seq, payload in diagnostics.frames(packet, {"malformed_datagrams": 0}):
            if (kind, channel) == (arstream.DATA_LOW_LATENCY, arstream.VIDEO_DATA_BUFFER):
                ack, frame = self.assembler.feed(payload, now)
                if ack is not None:
                    self.send(HEADER.pack(arstream.DATA, arstream.VIDEO_ACK_BUFFER, self._video_ack_seq,
                                          HEADER.size + len(ack)) + ack)
                    self._video_ack_seq = (self._video_ack_seq + 1) % 256
                if frame is not None:
                    self.frames_received += 1
                    if self.on_frame is not None:
                        self.on_frame(frame)
            elif channel in (EVENT_BUFFER, NAV_BUFFER) and len(payload) == 8 \
                    and payload[:4] == arstream.VIDEO_ENABLE_CHANGED_ID:
                state = int.from_bytes(payload[4:], "little")
                self.camera_state = {0: "enabled", 1: "disabled", 2: "error"}.get(state)
            elif (kind, channel) == (ACK, arstream.COMMAND_ACK_BUFFER + 128) and payload and \
                    self.enable_acked is False and payload[0] == self._last_enable_seq:
                self.enable_acked = True

    def enable_stream(self, enable=True):
        """Sends MediaStreaming.VideoEnable. Not a motion command."""
        self._last_enable_seq = self._command_seq
        self.enable_acked = False
        self.send(arstream.video_enable_frame(enable, self._command_seq))
        self._command_seq = (self._command_seq + 1) % 256


class UdpVideoLink(VideoMixin, UdpLink):
    def __init__(self, robot, bind, discovery_port=44444, *, on_frame=None, allow_loopback=False, clock=time.monotonic):
        super().__init__(robot, bind, discovery_port, allow_loopback=allow_loopback, clock=clock)
        self._video_init(on_frame)


def capture(link, seconds, *, enable=False, sleep=time.sleep, clock=time.monotonic, retry_period=0.5, retries=3):
    """Polls a video link for `seconds`; optionally (re)sends VideoEnable until acknowledged."""
    end = clock() + seconds
    sent, next_retry = 0, clock()
    while clock() < end:
        if enable and not link.enable_acked and sent < retries and clock() >= next_retry:
            link.enable_stream(True)
            sent += 1
            next_retry = clock() + retry_period
        link.poll()
        sleep(0.005)
    return {"frames_received": link.frames_received, "camera_state": link.camera_state,
            "enable_sent": sent, "enable_acked": link.enable_acked if enable else None,
            "battery_percent": link.battery_percent, **link.assembler.stats.as_dict(), **link.malformed}


def simulate(*, frames=30, loss=0.02, seed=7, record_dir=None, width=320, height=240):
    """Synthetic approach clip through a lossy fake stream; returns (report, observations)."""
    from .fake_camera import CameraFakeSumo
    from .fake_robot import SimLink, VirtualClock
    from .synthetic import approach_track, render_scene

    class SimVideoLink(VideoMixin, SimLink):
        pass

    track = approach_track(frames)
    jpegs = [render_scene(width, height, blob) for blob in track]
    clock = VirtualClock()
    robot = CameraFakeSumo(jpegs, fragment_size=400, loss=loss, seed=seed, loop=False)
    received = []
    link = SimVideoLink(robot, clock)
    link._video_init(received.append)
    report = capture(link, len(jpegs) / 15.0 + 0.5, enable=True, sleep=clock.sleep, clock=clock)
    # Ground truth labels keyed by the robot's frame number, which the clip keeps.
    labels = [{"frame": i, "objects": [] if blob is None else
               [{"label": "cat", "bbox": [blob.x, blob.y, blob.w, blob.h]}]} for i, blob in enumerate(track)]
    by_number = {item["frame"]: item for item in labels}
    ordered = [dict(by_number[f.frame_number], frame=i) for i, f in enumerate(received)]
    if record_dir is not None:
        with ClipWriter(record_dir, source="simulation") as writer:
            for frame in received:
                writer.write(frame)
    camera = CameraModel(width=width, height=height)
    observations = list(analyze(received, AnnotationDetector(ordered), CatEstimator(camera)))
    report.update(mode="simulation", frames_sent=robot.frames_sent, pcmd_received=robot.pcmd_received)
    return report, observations


def _detector(args):
    if args.detector == "annotations":
        if not args.labels:
            raise SystemExit("--labels is required with the annotations detector")
        return AnnotationDetector.from_file(args.labels)
    try:
        from . import detectors_cv  # noqa: PLC0415 - optional dependency
    except ImportError as exc:
        raise SystemExit(f"{args.detector} needs OpenCV: pip install -r requirements-vision.txt ({exc})")
    if args.detector == "haar":
        return detectors_cv.HaarCatFaceDetector()
    return detectors_cv.YoloxDetector(args.model or detectors_cv.YOLOX_DEFAULT_PATH)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    sim = sub.add_parser("simulate", help="offline synthetic stream (default)")
    sim.add_argument("--frames", type=int, default=30)
    sim.add_argument("--loss", type=float, default=0.02, help="fragment loss probability")
    sim.add_argument("--record", help="also write the received frames to this clip directory")
    sim.add_argument("--observations", action="store_true", help="print every observation as JSON lines")

    rec = sub.add_parser("record", help="capture the robot stream to a clip (needs --live)")
    rec.add_argument("--live", action="store_true")
    rec.add_argument("--robot")
    rec.add_argument("--bind")
    rec.add_argument("--seconds", type=float, default=10.0)
    rec.add_argument("--enable-stream", action="store_true", help="send MediaStreaming.VideoEnable(1)")
    rec.add_argument("--out", help="clip directory (default local/recordings/clip-...)")

    ana = sub.add_parser("analyze", help="run a detector over a clip, .mjpeg file or folder of JPEGs")
    ana.add_argument("clip")
    ana.add_argument("--detector", choices=("annotations", "haar", "yolox"), default="annotations")
    ana.add_argument("--labels", help="JSONL labels for the annotations detector")
    ana.add_argument("--model", help="YOLOX ONNX path (default local/models/yolox_nano.onnx)")
    ana.add_argument("--fps", type=float, default=15.0, help="frame rate for sources without timestamps")
    ana.add_argument("--hfov", type=float, default=CameraModel.hfov_deg, help="horizontal field of view, degrees")
    ana.add_argument("--cat-height", type=float, default=CameraModel.cat_height_m, help="assumed cat height, m")

    fetch = sub.add_parser("fetch-model", help="download the pinned YOLOX-Nano weights")
    fetch.add_argument("--out", default=None)

    args = parser.parse_args(argv)
    command = args.command or "simulate"

    if command == "simulate":
        report, observations = simulate(
            frames=getattr(args, "frames", 30), loss=getattr(args, "loss", 0.02), record_dir=getattr(args, "record", None))
        if getattr(args, "observations", False):
            for observation in observations:
                print(json.dumps(observation.to_dict()))
        seen = [o for o in observations if o.detected]
        report.update(observations=len(observations), cat_frames=len(seen),
                      nearest_m=min((o.distance_m for o in seen), default=None),
                      last_detected=observations[-1].detected if observations else None)
        # With --observations, stdout is pure observation JSONL; the summary goes to stderr.
        print(json.dumps(report, sort_keys=True), file=sys.stderr if getattr(args, "observations", False) else sys.stdout)
        return 0

    if command == "analyze":
        frames = list(read_frames(args.clip, fps=args.fps))
        if not frames:
            raise SystemExit("no frames found")
        camera = CameraModel(width=frames[0].width or 640, height=frames[0].height or 480,
                             hfov_deg=args.hfov, cat_height_m=args.cat_height)
        for observation in analyze(frames, _detector(args), CatEstimator(camera)):
            print(json.dumps(observation.to_dict()))
        return 0

    if command == "fetch-model":
        from . import detectors_cv  # noqa: PLC0415
        print(detectors_cv.fetch_model(args.out or detectors_cv.YOLOX_DEFAULT_PATH))
        return 0

    if command == "record":
        if not args.live:
            parser.error("record talks to a robot: pass --live with --robot and --bind (use simulate offline)")
        if not args.robot or not args.bind:
            parser.error("--live requires --robot and --bind")
        if not 0 < args.seconds <= 600:
            parser.error("--seconds must be in (0, 600]")
        out = args.out or default_clip_dir()
        writer = ClipWriter(out, source="jumping-sumo-front-camera")
        try:
            link = UdpVideoLink(args.robot, args.bind, on_frame=writer.write)
        except (OSError, ValueError) as exc:
            writer.close()
            print(json.dumps({"mode": "live", "error": type(exc).__name__}))
            return 1
        try:
            report = capture(link, args.seconds, enable=args.enable_stream)
        finally:
            link.close()
            writer.close()
        report.update(mode="live", clip=str(out), frames_written=writer.frames, clip_full=writer.full)
        print(json.dumps(report, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
