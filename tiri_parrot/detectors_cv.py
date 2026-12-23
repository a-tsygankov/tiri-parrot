"""Optional pixel detectors. Need `pip install -r requirements-vision.txt` (OpenCV 4.x + NumPy).

Nothing in the stdlib core imports this module; it is loaded only when a CLI
option or caller selects a pixel detector, so the core and its CI stay
dependency-free.

- HaarCatFaceDetector: OpenCV's bundled frontal cat-face cascade
  (haarcascade_frontalcatface_extended.xml, ships with opencv-python 4.x; OpenCV
  5 wheels dropped the cascades). No download. Finds frontal faces only, so its
  "no cat" answer is weak and reported with low confidence.
- YoloxDetector: YOLOX-Nano or -Tiny COCO models (Apache-2.0,
  Megvii-BaseDetection/YOLOX release 0.1.1rc0) run with cv2.dnn. Whole-body cat
  boxes (COCO class 15). Weights are fetched on request into local/models,
  never committed.
- RtDetrDetector: RT-DETRv2 R18 COCO (Apache-2.0, PekingU/rtdetr_v2_r18vd,
  ONNX export onnx-community/rtdetr_v2_r18vd-ONNX) run with onnxruntime, which
  cv2.dnn cannot load. Far better recall on real cat video (docs/VIDEO.md),
  about 10x slower than YOLOX-Nano on a CPU.
- RfDetrDetector: RF-DETR Nano COCO (Apache-2.0, Roboflow, ONNX export
  onnx-community/rfdetr_nano-ONNX), also with onnxruntime. Finds about twice as
  many cats as RT-DETR in dim pictures, in less time, but is less sure of them:
  its own limit is below the 60 % that play asks for (docs/RECOGNITION.md).

Neither detector has been evaluated on footage from this robot or of Tiri.
Confidence values, thresholds and absence confidence are starting points.
"""
import os
import sys
from pathlib import Path

import cv2
import numpy as np

from .vision import Detection, Detector, Scene

YOLOX_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx"
YOLOX_SHA256 = "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d"
YOLOX_DEFAULT_PATH = Path("local/models/yolox_nano.onnx")
_YOLOX_RELEASE = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/"
_RTDETR_REPO = ("https://huggingface.co/onnx-community/rtdetr_v2_r18vd-ONNX/resolve/"
                "936f90b6a476c6da4dfe053fc521af55285976ba/onnx/model.onnx")  # pinned revision
_RFDETR_REPO = ("https://huggingface.co/onnx-community/rfdetr_nano-ONNX/resolve/"
                "eae21cee0687a91bcf9fa071605c48d7705d2d91/onnx/model.onnx")  # pinned revision
# name -> (url, sha256, local path). All Apache-2.0.
MODELS = {
    "yolox-nano": (YOLOX_URL, YOLOX_SHA256, YOLOX_DEFAULT_PATH),
    "yolox-tiny": (_YOLOX_RELEASE + "yolox_tiny.onnx",
                   "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7",
                   Path("local/models/yolox_tiny.onnx")),
    "rtdetr": (_RTDETR_REPO, "583a236ac21c95a7fd94f284fc21485e42355bfef82c27011ba78fbc09ee87e2",
               Path("local/models/rtdetr_v2_r18vd.onnx")),
    "rfdetr-nano": (_RFDETR_REPO, "9cbac6b11ce34a03034e4d5a24cfac5f18632fd6761d1311dd640232088d7fee",
                    Path("local/models/rfdetr_nano.onnx")),
}
DEVICE_VARIABLE, INTEL_GRAPHICS = "TIRI_VISION_DEVICE", "intel-graphics"  # environment variable and its one value
ONNXRUNTIME = ("rtdetr", "rfdetr-nano")  # models that cv2.dnn cannot load
COCO_CAT = 15
OTHER_THRESHOLD = 0.25  # other things from this confidence are noted for recognition rules
COCO_NAMES = (
    "person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,parking meter,"
    "bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,frisbee,"
    "skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,"
    "cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,couch,"
    "potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,"
    "refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush").split(",")
# The 80 classes above by their number in the original COCO list of 90, which has gaps.
_COCO_90 = [n for n in range(1, 91) if n not in (12, 26, 29, 30, 45, 66, 68, 69, 71, 83)]
CAT_FACE_HEIGHT_M = 0.08  # assumed height of a cat's face box, for distance only


def decode(jpeg: bytes):
    """BGR image or None."""
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    return image if image is not None and image.size else None


def _clip_box(x, y, w, h, width, height):
    x0, y0 = max(0.0, x), max(0.0, y)
    x1, y1 = min(float(width), x + w), min(float(height), y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height)


class HaarCatFaceDetector(Detector):
    name = "haar-cat-face"
    absence_confidence = 0.3  # frontal faces only: absence of a face says little

    def __init__(self, *, scale_factor=1.1, min_neighbors=4, min_size=24):
        path = Path(cv2.data.haarcascades) / "haarcascade_frontalcatface_extended.xml"
        self.cascade = cv2.CascadeClassifier(str(path))
        if self.cascade.empty():
            raise RuntimeError(f"cat-face cascade not found at {path}; install opencv-python-headless 4.x")
        self.scale_factor, self.min_neighbors, self.min_size = scale_factor, min_neighbors, min_size

    def detect(self, frame):
        image = decode(frame.jpeg)
        if image is None:
            return None
        gray = cv2.equalizeHist(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        boxes, _levels, weights = self.cascade.detectMultiScale3(
            gray, scaleFactor=self.scale_factor, minNeighbors=self.min_neighbors,
            minSize=(self.min_size, self.min_size), outputRejectLevels=True)
        height, width = gray.shape
        out = []
        for (x, y, w, h), weight in zip(boxes, np.ravel(weights) if len(boxes) else []):
            box = _clip_box(float(x), float(y), float(w), float(h), width, height)
            if box is not None:
                confidence = float(1 / (1 + np.exp(-float(weight))))  # squash the stage weight to 0..1
                out.append(Detection("cat", confidence, box, CAT_FACE_HEIGHT_M))
        return out


def light_of(image):
    """Mean brightness, 0..1, without the black borders the Parrot camera adds around a narrow picture."""
    grey = image[::8, ::8].mean(axis=2)
    lit = grey > 8  # borders carry a little noise
    rows, columns = lit.mean(axis=1) > 0.02, lit.mean(axis=0) > 0.02
    return round(float(grey[rows][:, columns].mean()) / 255, 3) if rows.any() and columns.any() else 0.0


class CocoDetector(Detector):
    """A model that scores all 80 COCO classes for every box. `_raw(image)` returns
    (scores [n, 80], boxes [n, 4] as x, y, w, h, picture width, picture height) or None."""

    def detect(self, frame):
        self.scene = None
        image = decode(frame.jpeg)
        raw = None if image is None else self._raw(image)
        if raw is None:
            return None
        self.scene = Scene(light_of(image), tuple(self._others(raw, OTHER_THRESHOLD)))
        return self._pick(raw, raw[0][:, COCO_CAT], self.score_threshold, "cat")

    def _pick(self, raw, scores, threshold, label):
        _scores, boxes, width, height = raw
        keep = scores >= threshold
        if not keep.any():
            return []
        scores, boxes = scores[keep], boxes[keep].astype(float).tolist()
        result = []
        for i in np.ravel(cv2.dnn.NMSBoxes(boxes, scores.tolist(), threshold, self.nms_threshold)):
            box = _clip_box(*boxes[int(i)], width, height)
            if box is not None:
                result.append(Detection(label, float(scores[int(i)]), box))
        return result

    def candidates(self, image, cat_floor=0.05, other_floor=0.25):
        """What the model considered in a decoded picture, surest first: cats far below the normal
        limit, and the other things it saw. For explaining a miss, never for play."""
        raw = self._raw(image)
        if raw is None:
            return []
        scores = raw[0]
        out = self._pick(raw, scores[:, COCO_CAT], cat_floor, "cat")
        return sorted(out + self._others(raw, other_floor), key=lambda d: -d.confidence)

    def _others(self, raw, floor):
        scores = raw[0]
        return [d for k in np.flatnonzero(scores.max(axis=0) >= floor) if k != COCO_CAT
                for d in self._pick(raw, scores[:, k], floor, COCO_NAMES[k])]


class YoloxDetector(CocoDetector):
    name = "yolox-nano"
    absence_confidence = 0.7  # unvalidated: re-estimate from labelled robot footage

    def __init__(self, model_path=YOLOX_DEFAULT_PATH, *, input_size=416, score_threshold=0.2, nms_threshold=0.45):
        model_path = Path(model_path)
        if not model_path.is_file():
            raise FileNotFoundError(f"{model_path} missing; run python -m tiri_parrot.video fetch-model")
        self.net = cv2.dnn.readNetFromONNX(str(model_path))
        self.size = input_size
        # Boxes from 0.2 are returned so the tracker can keep a cat through a weak frame;
        # below the estimator's min_detection_confidence (0.4) they never start a track.
        self.score_threshold, self.nms_threshold = score_threshold, nms_threshold
        grids, strides = [], []
        for stride in (8, 16, 32):
            n = input_size // stride
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), stride))
        self._grid = np.concatenate(grids).astype(np.float32)
        self._stride = np.concatenate(strides).astype(np.float32)

    def _raw(self, image):
        height, width = image.shape[:2]
        ratio = min(self.size / height, self.size / width)
        resized = cv2.resize(image, (int(width * ratio), int(height * ratio)), interpolation=cv2.INTER_LINEAR)
        padded = np.full((self.size, self.size, 3), 114, np.uint8)
        padded[:resized.shape[0], :resized.shape[1]] = resized
        blob = padded.transpose(2, 0, 1)[None].astype(np.float32)  # BGR, no normalisation (YOLOX >= 0.1.1rc0)
        self.net.setInput(blob)
        out = self.net.forward()[0]
        if out.shape[0] != self._grid.shape[0]:
            return None
        xy = (out[:, :2] + self._grid) * self._stride / ratio
        wh = np.exp(out[:, 2:4]) * self._stride / ratio
        return out[:, 4:5] * out[:, 5:], np.concatenate((xy - wh / 2, wh), 1), width, height


def fetch_model(path=YOLOX_DEFAULT_PATH, *, url=YOLOX_URL, sha256=YOLOX_SHA256):
    """Downloads pinned weights (YOLOX-Nano by default) and checks the digest."""
    import hashlib  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - pinned https URL
        data = response.read(128 * 1024 * 1024)
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise ValueError(f"digest mismatch: got {digest}")
    path.write_bytes(data)
    return path


def fetch_named(name, path=None):
    """Downloads one of MODELS by name into its default path (or `path`)."""
    url, sha256, default = MODELS[name]
    return fetch_model(path or default, url=url, sha256=sha256)


class IntelGraphicsSession:
    """Runs a model on the Intel graphics of the computer with OpenVINO; stands in for an onnxruntime session.
    Calculates with full precision, so that results stay comparable with those of the processor."""

    def __init__(self, model_path, device=None):
        import openvino  # noqa: PLC0415 - optional
        core = openvino.Core()
        device = device or next((d for d in core.available_devices if d.startswith("GPU")
                                 and "Intel" in core.get_property(d, "FULL_DEVICE_NAME")), None)
        if device is None:
            raise RuntimeError("OpenVINO lists none")
        model = core.read_model(str(model_path))
        self.compiled = core.compile_model(model, device, {
            "PERFORMANCE_HINT": "LATENCY", "INFERENCE_PRECISION_HINT": "f32",
            "CACHE_DIR": str(Path(model_path).parent / "openvino-cache")})

    def run(self, names, feeds):
        result = self.compiled(feeds)
        return [result[self.compiled.output(n)] for n in names] if names else [result[o] for o in self.compiled.outputs]


def onnx_session(name, model_path, threads=None):
    model_path = Path(model_path)
    if not model_path.is_file():
        raise FileNotFoundError(f"{model_path} missing; run python -m tiri_parrot.video fetch-model --name {name}")
    try:
        import onnxruntime as ort  # noqa: PLC0415 - optional, only for these detectors
    except ImportError as exc:
        raise RuntimeError(f"the {name} detector needs onnxruntime: pip install -r requirements-vision.txt") from exc
    if os.environ.get(DEVICE_VARIABLE) == INTEL_GRAPHICS:
        try:
            return IntelGraphicsSession(model_path)
        except (ImportError, RuntimeError) as exc:
            print(f"{name}: no Intel graphics, using the processor ({str(exc).strip().splitlines()[0]})", file=sys.stderr)
    options = ort.SessionOptions()
    if threads:
        options.intra_op_num_threads = threads
    return ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])


def _corners(boxes):
    """Centre, width and height to top left corner, width and height."""
    out = boxes.copy()
    out[:, :2] -= out[:, 2:] / 2
    return out


class RtDetrDetector(CocoDetector):
    """RT-DETRv2 R18 COCO via onnxruntime. Input 640x640 RGB scaled to 0..1, no normalisation
    (the export's preprocessor_config: do_normalize false, do_pad false, stretch resize).
    Outputs 300 queries: logits (sigmoid per class) and boxes (cx, cy, w, h fractions)."""
    name = "rtdetr-v2-r18"
    absence_confidence = 0.7  # unvalidated: re-estimate from labelled robot footage

    def __init__(self, model_path=MODELS["rtdetr"][2], *, input_size=640, score_threshold=0.2,
                 nms_threshold=0.6, threads=None, session=None):
        self.session = session or onnx_session("rtdetr", model_path, threads)
        self.size, self.score_threshold, self.nms_threshold = input_size, score_threshold, nms_threshold

    def _raw(self, image):
        rgb = cv2.resize(image, (self.size, self.size), interpolation=cv2.INTER_LINEAR)[:, :, ::-1]
        blob = (rgb.transpose(2, 0, 1)[None].astype(np.float32) / 255.0)
        logits, boxes = self.session.run(None, {"pixel_values": blob})
        scores = 1 / (1 + np.exp(-logits[0].astype(np.float64)))
        return scores, _corners(boxes[0]), 1.0, 1.0


class RfDetrDetector(CocoDetector):
    """RF-DETR Nano COCO via onnxruntime. Input 384x384 RGB, stretched, normalised with the ImageNet
    mean and spread. Outputs 300 boxes (cx, cy, w, h fractions) and their logits for the 90 numbers of
    the original COCO list. Borders that keep the picture's shape were tried and find fewer cats."""
    name = "rfdetr-nano"
    absence_confidence = 0.7  # unvalidated: re-estimate from labelled robot footage
    MEAN = np.array([0.485, 0.456, 0.406], np.float32)
    SPREAD = np.array([0.229, 0.224, 0.225], np.float32)

    def __init__(self, model_path=MODELS["rfdetr-nano"][2], *, input_size=384, score_threshold=0.2,
                 nms_threshold=0.6, threads=None, session=None):
        self.session = session or onnx_session("rfdetr-nano", model_path, threads)
        self.size, self.score_threshold, self.nms_threshold = input_size, score_threshold, nms_threshold

    def _raw(self, image):
        rgb = cv2.resize(image, (self.size, self.size), interpolation=cv2.INTER_LINEAR)[:, :, ::-1]
        blob = ((rgb.astype(np.float32) / 255.0 - self.MEAN) / self.SPREAD).transpose(2, 0, 1)[None]
        boxes, logits = self.session.run(["pred_boxes", "logits"], {"pixel_values": blob})
        scores = 1 / (1 + np.exp(-logits[0][:, _COCO_90].astype(np.float64)))
        return scores, _corners(boxes[0]), 1.0, 1.0


def make_detector(name, path=None, **options):
    """The detector for a name in MODELS."""
    kind = {"rtdetr": RtDetrDetector, "rfdetr-nano": RfDetrDetector}.get(name, YoloxDetector)
    return kind(path or MODELS[name][2], **options)


VIDEO_SUFFIXES = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v")


def read_video(path, *, max_frames=9000, max_width=640, jpeg_quality=90):
    """Frames from an ordinary video file (anything OpenCV's FFmpeg build opens).

    Each frame is downscaled to at most `max_width` (the robot streams about
    640x480) and re-encoded as JPEG, so detectors see what they would see from
    the robot pipeline. Times come from the file's frame rate (15 fps if unknown).
    """
    from .arstream import Frame  # noqa: PLC0415
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot open video {path}")
    fps = capture.get(cv2.CAP_PROP_FPS) or 15.0
    if not 1 <= fps <= 240:
        fps = 15.0
    try:
        for index in range(max_frames):
            ok, image = capture.read()
            if not ok:
                return
            height, width = image.shape[:2]
            if width > max_width:
                image = cv2.resize(image, (max_width, round(height * max_width / width)), interpolation=cv2.INTER_AREA)
                height, width = image.shape[:2]
            ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
            if ok:
                yield Frame(jpeg.tobytes(), index / fps, index, None, width, height)
    finally:
        capture.release()


class OverlayWriter:
    """Writes frames with track boxes, ids, distance and the observation line to an .mp4 (or .avi)."""

    def __init__(self, path, fps=15.0):
        self.path, self.fps, self.writer = Path(path), fps, None
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, frame, detections, observation, camera):
        image = decode(frame.jpeg)
        if image is None:
            return
        height, width = image.shape[:2]
        if self.writer is None:
            fourcc = cv2.VideoWriter_fourcc(*("mp4v" if self.path.suffix.lower() != ".avi" else "MJPG"))
            self.writer = cv2.VideoWriter(str(self.path), fourcc, self.fps, (width, height))
        for det in detections:
            x, y, w, h = det.bbox
            p0, p1 = (int(x * width), int(y * height)), (int((x + w) * width), int((y + h) * height))
            colour = (0, 200, 0) if det.track_id is not None else (0, 200, 255)
            cv2.rectangle(image, p0, p1, colour, 2)
            label = f"#{det.track_id} " if det.track_id is not None else ""
            label += f"{det.confidence:.2f} {camera.distance_m(det)[0]:.2f}m"
            cv2.putText(image, label, (p0[0], max(12, p0[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, colour, 1)
        if observation is not None:
            o = observation
            text = f"detected={o.detected} conf={o.confidence:.2f}"
            if o.detected:
                speed = "-" if o.closing_speed_mps is None else f"{o.closing_speed_mps:+.2f}"
                text += f" d={o.distance_m:.2f}m v={speed}m/s b={o.bearing_deg:+.0f}"
            cv2.putText(image, text, (6, height - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        self.writer.write(image)

    def close(self):
        if self.writer is not None:
            self.writer.release()
