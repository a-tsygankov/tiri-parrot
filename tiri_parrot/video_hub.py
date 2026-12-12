"""In-process hand-off of the latest frame and detections to a UI server. Standard library only.

The control app polls latest_frame() and latest_detection_message(), or serves
mjpeg_chunks() as a multipart/x-mixed-replace body. Detection messages follow
the control-app WebSocket shape:

    {"type": "detection", "t": epoch_s, "frame_t": epoch_s,
     "objects": [{"label": "cat", "confidence": 0.9, "bbox": [x, y, w, h], "distance_m": 1.2}]}

bbox values are image fractions. Times are epoch seconds converted from the
host monotonic clock at publish time.
"""
import threading
import time

BOUNDARY = "tiriframe"
CONTENT_TYPE = f"multipart/x-mixed-replace; boundary={BOUNDARY}"


class VideoHub:
    def __init__(self, *, clock=time.monotonic, wall_clock=time.time):
        self._clock, self._wall = clock, wall_clock
        self._cond = threading.Condition()
        self._frame = None  # (frame_epoch, jpeg, sequence)
        self._message = None
        self._observation = None
        self._sequence = 0

    def _epoch(self, monotonic_t):
        return self._wall() - (self._clock() - monotonic_t)

    def publish(self, frame, detections, observation=None, camera=None):
        frame_t = frame.wall_time if frame.wall_time is not None else self._epoch(frame.captured_at)
        objects = []
        for det in detections:
            distance = None
            if camera is not None:
                distance = round(camera.distance_m(det)[0], 3)
            objects.append(det.to_dict(distance))
        message = {"type": "detection", "t": round(self._wall(), 3), "frame_t": round(frame_t, 3), "objects": objects}
        with self._cond:
            self._sequence += 1
            self._frame = (frame_t, frame.jpeg, self._sequence)
            self._message = message
            self._observation = observation
            self._cond.notify_all()

    def latest_frame(self):
        """(frame_epoch, jpeg_bytes) or None."""
        with self._cond:
            return None if self._frame is None else self._frame[:2]

    def latest_detection_message(self):
        with self._cond:
            return None if self._message is None else dict(self._message)

    def latest_observation(self):
        with self._cond:
            return self._observation

    def wait_frame(self, after_sequence=0, timeout=1.0):
        """Blocks until a frame newer than after_sequence; returns (sequence, jpeg) or None."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._frame is not None and self._frame[2] > after_sequence, timeout):
                return None
            return self._frame[2], self._frame[1]

    def mjpeg_chunks(self, *, timeout=1.0, stop=None):
        """Yields multipart chunks for each new frame until stop() is true or no frame for `timeout`."""
        sequence = 0
        while stop is None or not stop():
            item = self.wait_frame(sequence, timeout)
            if item is None:
                return
            sequence, jpeg = item
            yield (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n"
                   .encode("ascii") + jpeg + b"\r\n")
