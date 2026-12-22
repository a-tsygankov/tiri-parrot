"""Camera stream capture, recording and cat analysis. Offline by default; never sends motion.

    python -m tiri_parrot.video                       # simulate: synthetic cat, lossy stream, observations
    python -m tiri_parrot.video analyze CLIP --labels labels.jsonl
    python -m tiri_parrot.video analyze CLIP --detector yolox    # needs requirements-vision.txt
    python -m tiri_parrot.video analyze CLIP --detector yolox --tracks   # plus per-frame track lists
    python -m tiri_parrot.video evaluate                          # tracking vs per-frame on noisy synthetic truth
    python -m tiri_parrot.video fetch-model [--name rtdetr]       # pinned weights into local/models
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
from pathlib import Path

from . import arstream, diagnostics
from .arstream import FrameAssembler
from .bench import ACK, EVENT_BUFFER, HEADER, NAV_BUFFER, UdpLink
from .recording import ClipWriter, default_clip_dir, read_frames
from .recognition import REGISTRY, RuledEstimator
from .tracking import TrackingEstimator, snapshot
from .vision import AnnotationDetector, CameraModel, CatEstimator, VideoPerception, analyze

ESTIMATORS = {"tracking": TrackingEstimator, "per-frame": CatEstimator}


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


def simulate(*, frames=30, loss=0.02, seed=7, record_dir=None, width=320, height=240, estimator="tracking"):
    """Synthetic approach clip through a lossy fake stream; returns (report, observations)."""
    from .fake_camera import CameraFakeSumo
    from .fake_robot import SimLink, VirtualClock
    from .synthetic import approach_track, render_scene

    class SimVideoLink(VideoMixin, SimLink):
        pass

    # Tail longer than the tracker's coast window, so the clip ends with a confident 'no cat'.
    track = approach_track(frames, absent_tail=8)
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
    observations = list(analyze(received, AnnotationDetector(ordered), ESTIMATORS[estimator](camera)))
    report.update(mode="simulation", frames_sent=robot.frames_sent, pcmd_received=robot.pcmd_received)
    return report, observations


class _OverlayHub:
    """VideoPerception hub that draws each published frame into an OverlayWriter."""

    def __init__(self, writer):
        self.writer = writer

    def publish(self, frame, detections, observation=None, camera=None):
        self.writer.write(frame, detections, observation, camera)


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
    if args.detector == "rtdetr":
        return detectors_cv.RtDetrDetector(args.model or detectors_cv.MODELS["rtdetr"][2])
    name = "yolox-tiny" if args.detector == "yolox-tiny" else "yolox-nano"
    return detectors_cv.YoloxDetector(args.model or detectors_cv.MODELS[name][2])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    sim = sub.add_parser("simulate", help="offline synthetic stream (default)")
    sim.add_argument("--frames", type=int, default=30)
    sim.add_argument("--loss", type=float, default=0.02, help="fragment loss probability")
    sim.add_argument("--record", help="also write the received frames to this clip directory")
    sim.add_argument("--observations", action="store_true", help="print every observation as JSON lines")
    sim.add_argument("--estimator", choices=tuple(ESTIMATORS), default="tracking")

    rec = sub.add_parser("record", help="capture the robot stream to a clip (needs --live)")
    rec.add_argument("--live", action="store_true")
    rec.add_argument("--robot")
    rec.add_argument("--bind")
    rec.add_argument("--seconds", type=float, default=10.0)
    rec.add_argument("--enable-stream", action="store_true", help="send MediaStreaming.VideoEnable(1)")
    rec.add_argument("--out", help="clip directory (default local/recordings/clip-...)")

    ana = sub.add_parser("analyze", help="run a detector over a clip, .mjpeg file or folder of JPEGs")
    ana.add_argument("clip", help="clip directory, .mjpeg, JPEG folder, or a video file (.mp4 etc., needs OpenCV)")
    ana.add_argument("--detector", choices=("annotations", "haar", "yolox", "yolox-tiny", "rtdetr"),
                     default="annotations", help="yolox = YOLOX-Nano; rtdetr finds far more cats but is ~10x slower")
    ana.add_argument("--labels", help="JSONL labels for the annotations detector")
    ana.add_argument("--model", help="ONNX path (default: the detector's file in local/models)")
    ana.add_argument("--fps", type=float, default=15.0, help="frame rate for sources without timestamps")
    ana.add_argument("--hfov", type=float, default=CameraModel.hfov_deg, help="horizontal field of view, degrees")
    ana.add_argument("--cat-height", type=float, default=CameraModel.cat_height_m, help="assumed cat height, m")
    ana.add_argument("--estimator", choices=tuple(ESTIMATORS), default="tracking")
    ana.add_argument("--rules", help="recognition rules on top of tracking: Flexible, or a file saved by the simulator")
    ana.add_argument("--overlay", help="write an annotated video here (.mp4 or .avi, needs OpenCV)")
    ana.add_argument("--summary", action="store_true", help="print one summary line instead of per-frame JSON")
    ana.add_argument("--tracks", action="store_true",
                     help="print {observation, tracks} per frame instead of bare observations (tracking only)")

    ev = sub.add_parser("evaluate", help="score tracking vs per-frame estimators on noisy synthetic ground truth")
    ev.add_argument("--scenario", action="append", help="approach, crossing, retreat, two-cats (default all)")
    ev.add_argument("--seeds", type=int, default=20)
    ev.add_argument("--frames", type=int, default=45)
    ev.add_argument("--miss", type=float, default=0.15, help="chance a visible cat is missed on a frame")
    ev.add_argument("--false-positive", type=float, default=0.05, help="chance of a stray box per frame")
    ev.add_argument("--jitter", type=float, default=0.05, help="box noise as a fraction of box size")

    fetch = sub.add_parser("fetch-model", help="download pinned, sha256-checked detector weights")
    fetch.add_argument("--name", choices=("yolox-nano", "yolox-tiny", "rtdetr"), default="yolox-nano")
    fetch.add_argument("--out", default=None)

    args = parser.parse_args(argv)
    command = args.command or "simulate"

    if command == "simulate":
        report, observations = simulate(
            frames=getattr(args, "frames", 30), loss=getattr(args, "loss", 0.02), record_dir=getattr(args, "record", None),
            estimator=getattr(args, "estimator", "tracking"))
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
        if Path(args.clip).suffix.lower() in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"):
            try:
                from .detectors_cv import read_video  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise SystemExit(f"video files need OpenCV: pip install -r requirements-vision.txt ({exc})")
            frames = list(read_video(args.clip))
        else:
            frames = list(read_frames(args.clip, fps=args.fps))
        if not frames:
            raise SystemExit("no frames found")
        camera = CameraModel(width=frames[0].width or 640, height=frames[0].height or 480,
                             hfov_deg=args.hfov, cat_height_m=args.cat_height)
        if args.tracks and args.estimator != "tracking":
            parser.error("--tracks needs --estimator tracking")
        if args.rules and args.estimator != "tracking":
            parser.error("--rules needs --estimator tracking")
        estimator = ESTIMATORS[args.estimator](camera)
        if args.rules:
            try:
                estimator = RuledEstimator(estimator, REGISTRY.make(REGISTRY.load(args.rules)))
            except ValueError as exc:
                parser.error(str(exc))
        hub = overlay = None
        if args.overlay:
            try:
                from .detectors_cv import OverlayWriter  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise SystemExit(f"--overlay needs OpenCV: pip install -r requirements-vision.txt ({exc})")
            fps = 1 / (frames[1].captured_at - frames[0].captured_at) if len(frames) > 1 and \
                frames[1].captured_at > frames[0].captured_at else args.fps
            overlay = OverlayWriter(args.overlay, fps)
            hub = _OverlayHub(overlay)
        perception = VideoPerception(_detector(args), estimator, hub)
        counts = {"frames": 0, "detected_true": 0, "detected_false": 0, "unknown": 0, "track_ids": set()}
        for frame in frames:
            observation = perception.update(frame)
            counts["frames"] += 1
            counts[{True: "detected_true", False: "detected_false", None: "unknown"}[observation.detected]] += 1
            if args.rules:
                counts["likely"] = counts.get("likely", 0) + (observation.rule is not None)
            if args.estimator == "tracking":
                counts["track_ids"].update(t.id for t in estimator.tracks)
            if args.summary:
                continue
            if args.tracks:
                print(json.dumps({"observation": observation.to_dict(), "target": estimator.target_id,
                                  "tracks": snapshot(estimator)}))
            else:
                print(json.dumps(observation.to_dict()))
        if overlay is not None:
            overlay.close()
        if args.summary:
            counts["tracks"] = len(counts.pop("track_ids"))
            print(json.dumps(counts, sort_keys=True))
        return 0

    if command == "evaluate":
        from .vision_eval import SCENARIOS, NoiseModel, compare  # noqa: PLC0415
        names = args.scenario or list(SCENARIOS)
        unknown = [n for n in names if n not in SCENARIOS]
        if unknown:
            parser.error(f"unknown scenario {unknown[0]!r}; choose from {', '.join(SCENARIOS)}")
        if args.seeds < 1 or args.frames < 4:
            parser.error("--seeds must be >= 1 and --frames >= 4")
        noise = NoiseModel(miss=args.miss, false_positive=args.false_positive, jitter=args.jitter)
        print(json.dumps(compare(names, seeds=args.seeds, noise=noise, frames=args.frames), indent=1, sort_keys=True))
        return 0

    if command == "fetch-model":
        from . import detectors_cv  # noqa: PLC0415
        print(detectors_cv.fetch_named(args.name, args.out))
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
