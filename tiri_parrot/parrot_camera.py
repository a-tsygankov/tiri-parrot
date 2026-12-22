"""Makes a good camera's picture look like the Jumping Sumo's. Needs OpenCV and NumPy to run.

Used by the live simulator and scripts/eval_real_clips.py so that recognition is
tried on pictures as poor as the robot's. Reviews agree on 640x480 at 15 fps with
a wide-angle lens (sources in docs/LIVE-SIM.md). Everything else here (field of
view, blur, noise, JPEG quality, delay, loss) is an ESTIMATE until a recording
from the robot exists to compare with.
"""
import math
import random
from dataclasses import asdict, dataclass

WIDTH, HEIGHT = 640, 480
MOVING_BLUR = 4  # blur while the robot drives, as a multiple of the blur while it stands
LENS_SIGMA = 0.7  # softness of a small fixed-focus lens, in output pixels
LOSS_BURST = 3  # frames lost in a row when Wi-Fi stumbles, on average


@dataclass(frozen=True)
class Look:
    fov_deg: float = 70.0  # horizontal; the same placeholder as vision.CameraModel
    blur_px: float = 2.0  # motion blur while standing still
    poor_light: float = 0.35  # 0 daylight .. 1 dark room: noise, flat contrast, colour cast
    jpeg_quality: float = 45.0
    fps: float = 15.0
    delay_ms: float = 120.0
    loss: float = 0.05  # share of frames that never arrive


# name -> (minimum, maximum)
LIMITS = {"fov_deg": (40.0, 120.0), "blur_px": (0.0, 20.0), "poor_light": (0.0, 1.0), "jpeg_quality": (5.0, 95.0),
          "fps": (1.0, 30.0), "delay_ms": (0.0, 1000.0), "loss": (0.0, 0.8)}
PRESETS = {
    "daylight": Look(blur_px=1.0, poor_light=0.1, jpeg_quality=60.0, delay_ms=80.0, loss=0.01),
    "lamp light": Look(),
    "dim evening": Look(blur_px=4.0, poor_light=0.75, jpeg_quality=35.0, delay_ms=150.0, loss=0.08),
}


def presets():
    return {name: asdict(look) for name, look in PRESETS.items()}


class Degrader:
    """Applies the picture part of a Look: view, blur, resolution, light, compression."""

    def __init__(self, seed=0):
        self.rng = random.Random(seed)

    def __call__(self, jpeg, look, source_fov_deg, moving=False):
        """(robot-like JPEG 640x480, clean JPEG at most 640 long), or None when `jpeg` cannot be read.

        source_fov_deg is across the long side of the input. A narrower source than
        the robot's lens leaves black borders: the cat keeps the size in pixels it
        would really have.
        """
        import cv2
        import numpy as np
        image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return None
        height, width = image.shape[:2]
        shrink = min(1.0, WIDTH / max(width, height))
        clean = jpeg if shrink == 1.0 else self._encode(self._resize(image, shrink), 90)

        # 1 and 3: view and resolution, by matching the two focal lengths in pixels
        source_focal = max(width, height) / 2 / math.tan(math.radians(source_fov_deg) / 2)
        scale = WIDTH / 2 / math.tan(math.radians(look.fov_deg) / 2) / source_focal
        crop_w, crop_h = min(width, math.ceil(WIDTH / scale)), min(height, math.ceil(HEIGHT / scale))
        x, y = (width - crop_w) // 2, (height - crop_h) // 2
        part = self._resize(image[y:y + crop_h, x:x + crop_w], scale)[:HEIGHT, :WIDTH]
        out = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
        x, y = (WIDTH - part.shape[1]) // 2, (HEIGHT - part.shape[0]) // 2
        out[y:y + part.shape[0], x:x + part.shape[1]] = part
        out = cv2.GaussianBlur(out, (0, 0), LENS_SIGMA)

        # 2: motion blur, mostly sideways (turning) or up and down (bumps)
        length = look.blur_px * (MOVING_BLUR if moving else 1)
        if length >= 1:
            out = cv2.filter2D(out, -1, self._streak(length, self.rng.choice((0, 0, 90)) + self.rng.uniform(-15, 15)))

        if look.poor_light > 0:
            out = self._poor_light(out, look.poor_light)
        return self._encode(out, look.jpeg_quality), clean

    @staticmethod
    def _resize(image, scale):
        import cv2
        size = (max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale)))
        return cv2.resize(image, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)

    @staticmethod
    def _encode(image, quality):
        import cv2
        return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, round(quality)])[1].tobytes()

    @staticmethod
    def _streak(length, angle_deg):
        import cv2
        import numpy as np
        size = math.ceil(length) | 1
        kernel, middle, a = np.zeros((size, size), np.float32), size // 2, math.radians(angle_deg)
        dx, dy = round(math.cos(a) * middle), round(math.sin(a) * middle)
        cv2.line(kernel, (middle - dx, middle - dy), (middle + dx, middle + dy), 1.0)
        return kernel / kernel.sum()

    def _poor_light(self, image, amount):
        import cv2
        import numpy as np
        noise_rng = np.random.default_rng(self.rng.getrandbits(32))
        # contrast squeezed towards dark grey; blue suffers most, as under a warm lamp
        gain = np.array([1 - 0.6 * amount, 1 - 0.45 * amount, 1 - 0.4 * amount])  # B, G, R
        table = np.clip(np.arange(256)[:, None] * gain + 22 * amount, 0, 255).astype(np.uint8)
        image = cv2.LUT(image, table.reshape(1, 256, 3))
        # fine brightness noise plus coarse colour blotches
        fine = noise_rng.standard_normal((HEIGHT, WIDTH), np.float32) * (20 * amount)
        coarse = noise_rng.standard_normal((HEIGHT // 4, WIDTH // 4, 3), np.float32) * (14 * amount)
        noise = cv2.resize(coarse, (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR) + fine[:, :, None]
        return cv2.add(image, noise.astype(np.int16), dtype=cv2.CV_8U)


def to_source(box, look_fov_deg, source_fov_deg, width, height):
    """A box (x, y, w, h as shares) on the robot-like picture, placed on the original width x height picture."""
    ratio = (max(width, height) / 2 / math.tan(math.radians(source_fov_deg) / 2)) \
        / (WIDTH / 2 / math.tan(math.radians(look_fov_deg) / 2))
    share = lambda v, size, original: min(1.0, max(0.0, ((v - 0.5) * size * ratio + original / 2) / original))
    x0, x1 = share(box[0], WIDTH, width), share(box[0] + box[2], WIDTH, width)
    y0, y1 = share(box[1], HEIGHT, height), share(box[1] + box[3], HEIGHT, height)
    return (x0, y0, x1 - x0, y1 - y0)


def from_source(box, look_fov_deg, source_fov_deg, width, height):
    """The opposite of to_source, or None when the robot-like picture does not show that place."""
    ratio = (WIDTH / 2 / math.tan(math.radians(look_fov_deg) / 2)) \
        / (max(width, height) / 2 / math.tan(math.radians(source_fov_deg) / 2))
    share = lambda v, size, there: min(1.0, max(0.0, ((v - 0.5) * size * ratio + there / 2) / there))
    x0, x1 = share(box[0], width, WIDTH), share(box[0] + box[2], width, WIDTH)
    y0, y1 = share(box[1], height, HEIGHT), share(box[1] + box[3], height, HEIGHT)
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


class Link:
    """The Wi-Fi part of a Look: frame-rate cap, loss in bursts, delay. Standard library only."""

    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.waiting = []  # (arrives at, item)
        self.last_taken = -math.inf
        self.losing = False

    def send(self, item, now, look):
        """The camera took a picture now. True when it is on its way."""
        if now - self.last_taken < 0.7 / look.fps:  # slack for a source running at about the same rate
            return False
        self.last_taken = now
        if self.losing:
            self.losing = self.rng.random() >= 1 / LOSS_BURST
        elif look.loss > 0:
            self.losing = self.rng.random() < look.loss / (LOSS_BURST * (1 - look.loss))
        if self.losing and look.loss > 0:
            return False
        self.waiting.append((now + look.delay_ms / 1000, item))
        return True

    def receive(self, now):
        """Items that have arrived by now, oldest first, each with its arrival time."""
        arrived = [w for w in self.waiting if w[0] <= now]
        self.waiting = [w for w in self.waiting if w[0] > now]
        return arrived

    def next_arrival(self):
        return min((w[0] for w in self.waiting), default=None)
