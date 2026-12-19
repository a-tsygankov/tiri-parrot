import io
import json
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tiri_parrot import arstream, video
from tiri_parrot.arstream import Frame, FrameAssembler, encode_ack, fragment_frame, jpeg_info
from tiri_parrot.fake_camera import CameraFakeSumo
from tiri_parrot.fake_robot import LoopbackSumo
from tiri_parrot.recording import ClipWriter, read_clip, read_frames, split_mjpeg
from tiri_parrot.synthetic import Blob, approach_track, encode_gray_jpeg, render_scene
from tiri_parrot.video_hub import BOUNDARY, VideoHub
from tiri_parrot.vision import (AnnotationDetector, CameraModel, CatEstimator, CatObservation, Detection, Detector,
                                VideoPerception, analyze, observation)

JPEG = render_scene(64, 48, Blob(0.25, 0.25, 0.5, 0.5))
FULL = (1 << 128) - 1


def frame(t, number=None, jpeg=JPEG):
    return Frame(jpeg, t, number, None, 64, 48)


class ProtocolTests(unittest.TestCase):
    def test_header_and_malformed_payloads(self):
        payload = struct.pack("<HBBB", 513, 1, 2, 3) + b"xy"
        self.assertEqual(arstream.parse_data_header(payload), (513, 1, 2, 3, b"xy"))
        for bad in (b"", struct.pack("<HBBB", 1, 0, 0, 1), struct.pack("<HBBB", 1, 0, 3, 3) + b"x",
                    struct.pack("<HBBB", 1, 0, 0, 0) + b"x", struct.pack("<HBBB", 1, 0, 0, 129) + b"x"):
            with self.subTest(bad=bad):
                self.assertIsNone(arstream.parse_data_header(bad))

    def test_ack_layout_is_frame_number_then_high_then_low(self):
        bits = (1 << 0) | (1 << 64) | (1 << 127)
        packet = encode_ack(0x1234, bits)
        self.assertEqual(packet, bytes.fromhex("3412") + (1 | 1 << 63).to_bytes(8, "little") + (1).to_bytes(8, "little"))
        self.assertEqual(arstream.decode_ack(packet), (0x1234, bits))

    def test_video_enable_frame_bytes(self):
        self.assertEqual(arstream.video_enable_frame(True, 5), bytes.fromhex("04 0b 05 0c000000 03120000 01"))
        self.assertEqual(arstream.video_enable_frame(False, 261)[-1], 0)
        with self.assertRaises(ValueError):
            arstream.video_enable_frame(1, 0)

    def test_reassembles_out_of_order_and_presets_unused_ack_bits(self):
        parts = fragment_frame(JPEG, 7, fragment_size=100)
        self.assertGreater(len(parts), 2)
        asm = FrameAssembler(clock=lambda: 0.0, wall_clock=lambda: 0.0)
        ack, done = asm.feed(parts[-1], 1.0)
        number, bits = arstream.decode_ack(ack)
        self.assertEqual(number, 7)
        self.assertEqual(bits, (FULL ^ ((1 << len(parts)) - 1)) | 1 << (len(parts) - 1))
        self.assertIsNone(done)
        for part in reversed(parts[:-1]):
            ack, done = asm.feed(part, 1.1)
        self.assertEqual(arstream.decode_ack(ack)[1], FULL)
        self.assertEqual(done.jpeg, JPEG)
        self.assertEqual((done.frame_number, done.captured_at, done.width, done.height), (7, 1.0, 64, 48))

    def test_duplicates_incomplete_frames_gaps_and_wraparound(self):
        asm = FrameAssembler(clock=lambda: 0.0, wall_clock=lambda: 0.0)
        for part in fragment_frame(JPEG, 65534, 200):
            asm.feed(part)
        first = fragment_frame(JPEG, 65535, 200)
        asm.feed(first[0])
        asm.feed(first[0])  # duplicate, frame never completes
        out = [asm.feed(part)[1] for part in fragment_frame(JPEG, 1, 200)]
        self.assertIsNotNone(out[-1])
        stats = asm.stats
        self.assertEqual((stats.frames_completed, stats.frames_incomplete, stats.duplicate_fragments,
                          stats.frame_number_gaps), (2, 1, 1, 2))  # 65535 and 0 skipped

    def test_invalid_jpeg_is_not_delivered(self):
        asm = FrameAssembler(clock=lambda: 0.0, wall_clock=lambda: 0.0)
        ack, done = asm.feed(fragment_frame(b"not a jpeg", 3)[0])
        self.assertIsNotNone(ack)
        self.assertIsNone(done)
        self.assertEqual(asm.stats.invalid_jpeg, 1)

    def test_jpeg_info(self):
        self.assertEqual(jpeg_info(JPEG), (64, 48, 1))
        self.assertEqual(jpeg_info(JPEG + b"\0\0"), (64, 48, 1))
        for bad in (JPEG[:-2], JPEG[:40], b"\xff\xd8\xff\xd9", b"GIF89a", b""):
            with self.subTest(size=len(bad)):
                self.assertIsNone(jpeg_info(bad))

    def test_encoder_rejects_wrong_pixel_count(self):
        with self.assertRaises(ValueError):
            encode_gray_jpeg([0] * 10, 4, 4)


class RecordingTests(unittest.TestCase):
    def test_round_trip_limits_and_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip"
            with ClipWriter(clip, source="test", max_frames=2) as writer:
                self.assertTrue(writer.write(frame(10.0, 4)))
                self.assertTrue(writer.write(frame(10.5, 5)))
                self.assertFalse(writer.write(frame(11.0, 6)))
                self.assertTrue(writer.full)
            frames = list(read_clip(clip, start_at=100.0))
            self.assertEqual([(f.captured_at, f.frame_number, f.jpeg) for f in frames],
                             [(100.0, 4, JPEG), (100.5, 5, JPEG)])
            with self.assertRaises(FileExistsError):
                ClipWriter(clip)
            raw = (clip / "frames.mjpeg").read_bytes()
            self.assertEqual(list(split_mjpeg(b"junk" + raw + JPEG[:30])), [JPEG, JPEG])
            mjpeg = Path(tmp) / "x.mjpeg"
            mjpeg.write_bytes(raw)
            self.assertEqual([f.captured_at for f in read_frames(mjpeg, fps=4)], [0.0, 0.25])
            folder = Path(tmp) / "jpgs"
            folder.mkdir()
            (folder / "b.jpg").write_bytes(JPEG)
            (folder / "a.jpg").write_bytes(JPEG)
            (folder / "c.txt").write_text("x")
            self.assertEqual(len(list(read_frames(folder))), 2)

    def test_byte_limit(self):
        with tempfile.TemporaryDirectory() as tmp, ClipWriter(Path(tmp) / "c", max_bytes=len(JPEG)) as writer:
            self.assertTrue(writer.write(frame(0.0)))
            self.assertFalse(writer.write(frame(0.1)))


def cat(x=0.45, y=0.3, w=0.1, h=0.2, confidence=0.9, label="cat"):
    return Detection(label, confidence, (x, y, w, h))


class FixedDetector(Detector):
    absence_confidence = 0.9

    def __init__(self, results):
        self.results = list(results)

    def detect(self, frame):
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class VisionTests(unittest.TestCase):
    def test_detection_validation(self):
        for bbox, conf in (((0.5, 0.5, 0.6, 0.1), 0.5), ((0, 0, 0, 0.1), 0.5), ((0, 0, 0.1, 0.1), 1.5)):
            with self.subTest(bbox=bbox), self.assertRaises(ValueError):
                Detection("cat", conf, bbox)

    def test_bearing_and_distance_geometry(self):
        cam = CameraModel(width=640, height=480, hfov_deg=90.0, cat_height_m=0.25)
        self.assertAlmostEqual(cam.focal_px, 320.0)
        self.assertAlmostEqual(cam.camera_bearing_deg(cat(x=0.45, w=0.1)), 0.0)
        self.assertAlmostEqual(cam.camera_bearing_deg(cat(x=0.9, w=0.1)), 41.9872, places=3)
        self.assertLess(cam.camera_bearing_deg(cat(x=0.0, w=0.1)), 0)
        self.assertAlmostEqual(CameraModel(retreat_reverse=False).retreat_bearing_deg(cat(x=0.45, w=0.1)), -180.0)
        distance, truncated = cam.distance_m(cat(y=0.3, h=0.2))  # 96 px tall
        self.assertAlmostEqual(distance, 320 * 0.25 / 96)
        self.assertFalse(truncated)
        distance, truncated = cam.distance_m(cat(y=0.6, h=0.4))  # cut off by the bottom edge
        self.assertTrue(truncated)
        self.assertAlmostEqual(distance, 320 * 0.25 / 480)  # never farther than a frame-filling cat

    def test_presence_is_immediate_absence_is_debounced(self):
        est = CatEstimator(absent_frames=3)
        seq = [[], [], [cat()], [], [], [], [cat(label="dog")], [cat(confidence=0.1)]]
        out = [est.update(frame(i / 10), d, 0.9)[0] for i, d in enumerate(seq)]
        self.assertEqual([o.detected for o in out], [None, None, True, None, None, False, False, False])
        self.assertEqual(out[5].confidence, 0.9)
        self.assertEqual(out[2].source, "front-camera")

    def test_nearest_cat_closing_speed_and_reset_on_unknown(self):
        est = CatEstimator(speed_smoothing=1.0, min_speed_samples=1)
        far, near = cat(h=0.1), cat(h=0.2)
        first = est.update(frame(0.0), [far], 0.9)[0]
        self.assertIsNone(first.closing_speed_mps)
        second, chosen = est.update(frame(0.1), [far, near], 0.9)
        self.assertIs(chosen, near)
        self.assertGreater(second.closing_speed_mps, 0)
        self.assertAlmostEqual(second.closing_speed_mps, (first.distance_m - second.distance_m) / 0.1, places=1)
        receding = est.update(frame(0.2), [far], 0.9)[0]
        self.assertLess(receding.closing_speed_mps, 0)
        unknown = est.update(frame(0.3), None, 0.9)[0]
        self.assertIsNone(unknown.detected)
        self.assertIsNone(est.update(frame(0.4), [far], 0.9)[0].closing_speed_mps)

    def test_closing_speed_waits_for_two_differences(self):
        est = CatEstimator()
        speeds = [est.update(frame(i / 10), [cat(h=0.1 + 0.02 * i)], 0.9)[0].closing_speed_mps for i in range(4)]
        self.assertEqual(speeds[:2], [None, None])
        self.assertGreater(speeds[2], 0)
        self.assertGreater(speeds[3], 0)

    def test_truncated_box_lowers_confidence(self):
        obs = CatEstimator().update(frame(0.0), [cat(y=0.5, h=0.5, confidence=1.0)], 0.9)[0]
        self.assertAlmostEqual(obs.confidence, 0.8)

    def test_perception_keeps_capture_time_and_crash_means_unknown(self):
        hub = VideoHub(clock=lambda: 50.0, wall_clock=lambda: 1000.0)
        p = VideoPerception(FixedDetector([[cat()], RuntimeError("boom")]), hub=hub)
        self.assertIsNone(p.latest(0.0))
        p.update(frame(1.0))
        self.assertEqual(p.latest(99.0).observed_at, 1.0)
        self.assertTrue(p.latest(99.0).detected)
        p.update(frame(2.0))
        self.assertIsNone(p.latest(99.0).detected)
        self.assertEqual(p.latest(99.0).observed_at, 2.0)

    def test_observations_are_the_play_logic_class_and_never_trusted_absent(self):
        from tiri_parrot import perception
        obs = observation(1.5, True, 0.8, 0.1, 5.0, 0.9)
        self.assertIsInstance(obs, perception.CatObservation)
        self.assertEqual(obs.to_dict(), {"schema": 1, "observed_at": 1.5, "detected": True, "distance_m": 0.8,
                                         "closing_speed_mps": 0.1, "bearing_deg": 5.0, "confidence": 0.9,
                                         "source": "front-camera"})
        self.assertEqual(perception.CatObservation.from_dict(obs.to_dict()), obs)
        absent = observation(2.0, False, confidence=0.99)
        self.assertNotIn(absent.source, perception.WIDE_VIEW_SOURCES)

    def test_annotation_detector_by_index_and_time(self):
        det = AnnotationDetector([{"frame": 0, "objects": [{"bbox": [0.1, 0.1, 0.2, 0.2]}]},
                                  {"t": 1.0, "objects": []}])
        self.assertEqual(det.detect(frame(5.0))[0].label, "cat")
        self.assertIsNone(det.detect(frame(5.5)))
        self.assertEqual(det.detect(frame(6.01)), [])
        with self.assertRaises(ValueError):
            AnnotationDetector([{"objects": []}])


class HubTests(unittest.TestCase):
    def test_messages_and_mjpeg_chunks(self):
        hub = VideoHub(clock=lambda: 100.0, wall_clock=lambda: 1_000_000.0)
        self.assertIsNone(hub.latest_frame())
        self.assertIsNone(hub.wait_frame(timeout=0.01))
        hub.publish(frame(99.5), [cat(confidence=0.75)], None, CameraModel())
        t, jpeg = hub.latest_frame()
        self.assertEqual((t, jpeg), (999_999.5, JPEG))
        message = hub.latest_detection_message()
        self.assertEqual(message["type"], "detection")
        self.assertEqual(message["frame_t"], 999_999.5)
        self.assertEqual(set(message["objects"][0]), {"label", "confidence", "bbox", "distance_m"})
        self.assertEqual(message["objects"][0]["bbox"], [0.45, 0.3, 0.1, 0.2])
        chunks = list(hub.mjpeg_chunks(timeout=0.01))
        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0].startswith(f"--{BOUNDARY}\r\nContent-Type: image/jpeg".encode()))
        self.assertTrue(chunks[0].endswith(JPEG + b"\r\n"))


class PipelineTests(unittest.TestCase):
    def test_simulation_sends_no_motion_and_tracks_the_cat(self):
        report, observations = video.simulate(frames=12, loss=0.0)
        self.assertEqual(report["pcmd_received"], 0)
        self.assertTrue(report["enable_acked"])
        self.assertEqual(report["frames_received"], report["frames_sent"])
        detected = [o.detected for o in observations]
        self.assertEqual(detected[:3], [None, None, False])
        self.assertTrue(all(detected[3:15]))
        self.assertIs(detected[-1], False)
        distances = [o.distance_m for o in observations if o.detected]
        self.assertEqual(distances, sorted(distances, reverse=True))

    def test_simulated_loss_drops_incomplete_frames_only(self):
        report, observations = video.simulate(frames=30, loss=0.05, seed=3)
        self.assertGreater(report["frames_incomplete"], 0)
        self.assertEqual(report["invalid_jpeg"], 0)
        self.assertEqual(report["frames_received"], len(observations))

    def test_default_cli_is_offline(self):
        with patch.object(socket, "socket", side_effect=AssertionError), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(video.main([]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual((report["mode"], report["pcmd_received"]), ("simulation", 0))

    def test_observations_mode_keeps_stdout_pure_jsonl(self):
        with redirect_stdout(io.StringIO()) as out, patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(video.main(["simulate", "--observations", "--frames", "4"]), 0)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertTrue(rows and all(set(r) == set(CatObservation(0, None).to_dict()) for r in rows))
        self.assertEqual(json.loads(err.getvalue())["mode"], "simulation")

    def test_record_requires_live_and_addresses(self):
        for argv in (["record"], ["record", "--live"], ["record", "--live", "--robot", "192.168.2.1"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), \
                    patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                video.main(argv)

    def test_record_then_analyze_with_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip"
            video.simulate(frames=5, loss=0.0, record_dir=clip)
            n = len(list(read_clip(clip)))
            labels = Path(tmp) / "labels.jsonl"
            labels.write_text("\n".join(json.dumps({"frame": i, "objects": [
                {"label": "cat", "bbox": [0.4, 0.3, 0.2, 0.3], "confidence": 0.9}]}) for i in range(n)))
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(video.main(["analyze", str(clip), "--labels", str(labels)]), 0)
            rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(rows), n)
        self.assertTrue(all(r["detected"] and r["schema"] == 1 for r in rows))


class DependencyTests(unittest.TestCase):
    def test_core_video_modules_import_no_third_party_packages(self):
        code = ("import sys; import tiri_parrot.video, tiri_parrot.vision, tiri_parrot.video_hub, "
                "tiri_parrot.recording, tiri_parrot.synthetic, tiri_parrot.fake_camera; "
                "bad = {'cv2', 'numpy'} & set(sys.modules); assert not bad, bad")
        subprocess.run([sys.executable, "-c", code], check=True, cwd=Path(__file__).resolve().parents[1])


class LoopbackTests(unittest.TestCase):
    def test_real_udp_capture_acks_fragments_and_never_pilots(self):
        jpegs = [render_scene(160, 120, blob) for blob in approach_track(4)]
        robot = CameraFakeSumo(jpegs, fps=30.0, fragment_size=300)
        sumo = LoopbackSumo(robot=robot)
        received = []
        try:
            link = video.UdpVideoLink("127.0.0.1", "127.0.0.1", sumo.discovery_port, on_frame=received.append,
                                      allow_loopback=True)
            try:
                report = video.capture(link, 0.8, enable=True)
            finally:
                link.close()
        finally:
            sumo.close()
        self.assertGreaterEqual(report["frames_received"], 5)
        self.assertTrue(report["enable_acked"])
        self.assertEqual(report["camera_state"], "enabled")
        self.assertEqual(robot.enable_commands[0], 1)
        self.assertEqual(robot.pcmd_received, 0)
        self.assertTrue(any(bits == FULL for _n, bits in robot.stream_acks))
        self.assertTrue(all(f.jpeg in jpegs for f in received))
        self.assertTrue(all(isinstance(f.captured_at, float) and f.captured_at <= time.monotonic() for f in received))


if __name__ == "__main__":
    unittest.main()
