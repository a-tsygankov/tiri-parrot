"""Optional OpenCV detector tests. Skipped unless requirements-vision.txt is installed.

The YOLOX test also needs the weights: run `python -m tiri_parrot.video fetch-model`
or set TIRI_YOLOX_MODEL to an existing yolox_nano.onnx.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tiri_parrot import video
from tiri_parrot.arstream import Frame
from tiri_parrot.synthetic import Blob, encode_gray_jpeg, render_scene
from tiri_parrot.vision import CatEstimator, VideoPerception

try:
    import cv2
    import numpy as np

    from tiri_parrot import detectors_cv
except ImportError:  # optional dependency
    cv2 = None


@unittest.skipIf(cv2 is None, "OpenCV not installed (pip install -r requirements-vision.txt)")
class OpenCvTests(unittest.TestCase):
    def test_stdlib_encoder_output_decodes_to_the_drawn_pixels(self):
        pixels = [(x * 4 + y * 2) % 256 for y in range(32) for x in range(48)]
        image = cv2.imdecode(np.frombuffer(encode_gray_jpeg(pixels, 48, 32, quality=95), np.uint8),
                             cv2.IMREAD_GRAYSCALE)
        self.assertEqual(image.shape, (32, 48))
        self.assertLess(np.abs(image.astype(int) - np.array(pixels).reshape(32, 48)).mean(), 3.0)
        scene = detectors_cv.decode(render_scene(160, 120, Blob(0.3, 0.3, 0.4, 0.6)))
        self.assertEqual(scene.shape, (120, 160, 3))
        self.assertLess(int(scene[int(120 * 0.7), 80, 0]), 70)  # inside the dark blob
        self.assertGreater(int(scene[5, 5, 0]), 180)  # wall

    def test_undecodable_frame_means_unknown(self):
        detector = detectors_cv.HaarCatFaceDetector()
        frame = Frame(b"\xff\xd8garbage\xff\xd9", 0.0)
        self.assertIsNone(detector.detect(frame))
        self.assertIsNone(VideoPerception(detector, CatEstimator()).update(frame).detected)

    def test_haar_cascade_loads_and_ignores_a_blank_floor(self):
        detector = detectors_cv.HaarCatFaceDetector()
        self.assertEqual(detector.detect(Frame(render_scene(320, 240, None), 0.0)), [])
        self.assertLess(detector.absence_confidence, 0.6)  # never a trusted "no cat"

    def test_yolox_runs_on_synthetic_frames(self):
        path = Path(os.environ.get("TIRI_YOLOX_MODEL", detectors_cv.YOLOX_DEFAULT_PATH))
        if not path.is_file():
            self.skipTest(f"{path} missing; run python -m tiri_parrot.video fetch-model")
        detector = detectors_cv.YoloxDetector(path)
        self.assertEqual(detector.detect(Frame(render_scene(320, 240, None), 0.0)), [])
        result = detector.detect(Frame(render_scene(320, 240, Blob(0.3, 0.3, 0.4, 0.6)), 0.0))
        self.assertIsInstance(result, list)  # a toy blob is not expected to look like a cat

    def test_video_file_input_tracks_and_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "in.avi", Path(tmp) / "overlay.avi"
            writer = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (160, 120))
            blobs = [Blob(0.1 + 0.04 * i, 0.3, 0.3, 0.5) for i in range(8)]
            for blob in blobs:
                writer.write(detectors_cv.decode(render_scene(160, 120, blob)))
            writer.release()
            frames = list(detectors_cv.read_video(src))
            self.assertEqual(len(frames), 8)
            self.assertAlmostEqual(frames[1].captured_at, 0.1, places=3)
            self.assertEqual((frames[0].width, frames[0].height), (160, 120))
            labels = Path(tmp) / "labels.jsonl"
            labels.write_text("\n".join(json.dumps({"frame": i, "objects": [
                {"bbox": [b.x, b.y, b.w, b.h], "confidence": 0.7}]}) for i, b in enumerate(blobs)))
            with redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(video.main(["analyze", str(src), "--labels", str(labels), "--overlay", str(out),
                                             "--summary"]), 0)
            summary = json.loads(stdout.getvalue())
            self.assertEqual((summary["frames"], summary["detected_true"], summary["tracks"]), (8, 8, 1))
            self.assertEqual(len(list(detectors_cv.read_video(out))), 8)

    def test_rtdetr_postprocessing_with_a_fake_session(self):
        class FakeSession:
            def __init__(self):
                self.inputs = None

            def run(self, _outputs, feeds):
                self.inputs = feeds
                logits = np.full((1, 300, 80), -9.0, np.float32)
                boxes = np.zeros((1, 300, 4), np.float32) + 0.1
                logits[0, 0, 15], boxes[0, 0] = 2.0, (0.5, 0.6, 0.4, 0.5)  # cat, sigmoid ~0.88
                logits[0, 1, 15], boxes[0, 1] = 1.5, (0.51, 0.6, 0.4, 0.5)  # duplicate, suppressed
                logits[0, 2, 16], boxes[0, 2] = 5.0, (0.2, 0.2, 0.1, 0.1)  # a dog, ignored
                logits[0, 3, 15], boxes[0, 3] = -2.0, (0.9, 0.9, 0.1, 0.1)  # weak cat, below 0.2
                return logits, boxes

        session = FakeSession()
        detector = detectors_cv.RtDetrDetector(session=session)
        result = detector.detect(Frame(render_scene(320, 240, None), 0.0))
        self.assertEqual(session.inputs["pixel_values"].shape, (1, 3, 640, 640))
        self.assertLessEqual(float(session.inputs["pixel_values"].max()), 1.0)
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0].confidence, 1 / (1 + np.exp(-2.0)), places=4)
        self.assertEqual(tuple(round(v, 3) for v in result[0].bbox), (0.3, 0.35, 0.4, 0.5))
        self.assertIsNone(detector.detect(Frame(b"\xff\xd8bad\xff\xd9", 0.0)))

    def test_rfdetr_postprocessing_with_a_fake_session(self):
        class FakeSession:
            def run(self, outputs, feeds):
                self.outputs, self.inputs = outputs, feeds
                logits = np.full((1, 300, 91), -9.0, np.float32)
                boxes = np.zeros((1, 300, 4), np.float32) + 0.1
                logits[0, 0, 17], boxes[0, 0] = -0.5, (0.5, 0.6, 0.4, 0.5)  # cat is 17 of 90, sigmoid ~0.38
                logits[0, 1, 18], boxes[0, 1] = 1.0, (0.2, 0.2, 0.1, 0.1)  # a dog
                logits[0, 2, 90], boxes[0, 2] = 1.0, (0.8, 0.2, 0.1, 0.1)  # the last one, a toothbrush
                logits[0, 3, 12], boxes[0, 3] = 5.0, (0.8, 0.8, 0.1, 0.1)  # a number without a class
                return boxes, logits

        session = FakeSession()
        detector = detectors_cv.RfDetrDetector(session=session)
        white = cv2.imencode(".png", np.full((240, 320, 3), 255, np.uint8))[1].tobytes()
        result = detector.detect(Frame(white, 0.0))
        blob = session.inputs["pixel_values"]
        self.assertEqual((session.outputs, blob.shape), (["pred_boxes", "logits"], (1, 3, 384, 384)))
        self.assertEqual([round(float(v), 3) for v in blob[0, :, 0, 0]], [2.249, 2.429, 2.64])  # white, normalised
        self.assertEqual([(d.label, tuple(round(v, 3) for v in d.bbox)) for d in result], [("cat", (0.3, 0.35, 0.4, 0.5))])
        self.assertAlmostEqual(result[0].confidence, 1 / (1 + np.exp(0.5)), places=4)
        self.assertEqual(sorted(d.label for d in detector.scene.others), ["dog", "toothbrush"])

    def test_without_intel_graphics_the_processor_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m.onnx"
            model.write_bytes(b"x")
            runtime = SimpleNamespace(SessionOptions=SimpleNamespace, InferenceSession=lambda path, *_a, **_k: ("cpu", path))
            core = SimpleNamespace(available_devices=["CPU", "GPU.0"], get_property=lambda *_: "NVIDIA RTX")
            with patch.dict(sys.modules, {"onnxruntime": runtime, "openvino": SimpleNamespace(Core=lambda: core)}), \
                    patch.dict(os.environ, {detectors_cv.DEVICE_VARIABLE: detectors_cv.INTEL_GRAPHICS}), \
                    redirect_stderr(io.StringIO()) as said:
                self.assertEqual(detectors_cv.onnx_session("rtdetr", model), ("cpu", str(model)))
            self.assertIn("using the processor", said.getvalue())

    def test_intel_graphics_is_chosen_by_name(self):
        ran = {}

        class Compiled(dict):
            outputs = ("pred_boxes", "logits")

            def output(self, name):
                return name

            def __call__(self, feeds):
                return {"pred_boxes": 1, "logits": 2}

        class Core:
            available_devices = ["CPU", "GPU.0", "GPU.1"]

            def get_property(self, device, _name):
                return {"CPU": "Intel Core", "GPU.0": "NVIDIA RTX", "GPU.1": "Intel(R) Iris(R) Xe Graphics (iGPU)"}[device]

            def read_model(self, path):
                return path

            def compile_model(self, _model, device, options):
                ran.update(device=device, **options)
                return Compiled()

        with patch.dict(sys.modules, {"openvino": SimpleNamespace(Core=Core)}):
            session = detectors_cv.IntelGraphicsSession("local/models/m.onnx")
        self.assertEqual((ran["device"], ran["INFERENCE_PRECISION_HINT"]), ("GPU.1", "f32"))
        self.assertEqual((session.run(["logits"], {}), session.run(None, {})), ([2], [1, 2]))

    def test_make_detector_picks_the_class_for_every_model(self):
        for name, kind in (("rtdetr", detectors_cv.RtDetrDetector), ("rfdetr-nano", detectors_cv.RfDetrDetector)):
            self.assertIsInstance(detectors_cv.make_detector(name, session=object()), kind)
            with self.assertRaisesRegex(FileNotFoundError, f"--name {name}"):
                detectors_cv.make_detector(name, "local/models/missing.onnx")
        self.assertEqual({"rtdetr", "rfdetr-nano"}, set(detectors_cv.ONNXRUNTIME))

    def test_model_registry_is_pinned(self):
        for name, (url, sha256, path) in detectors_cv.MODELS.items():
            self.assertTrue(url.startswith("https://"), name)
            self.assertEqual(len(sha256), 64, name)
            self.assertEqual(path.parent, Path("local/models"), name)


if __name__ == "__main__":
    unittest.main()
