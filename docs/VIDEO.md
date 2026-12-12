# Video stream and cat observations

Status 2026-12-12: offline only. Every frame so far is synthetic or a public sample photo used for a local check. No frame has been received from the physical robot.

## Pipeline

```
robot buffer 125 --ARStream fragments--> arstream.FrameAssembler --JPEG Frame--> recording.ClipWriter (optional)
                                              |                                    |
                                   acks on buffer 13                     vision.VideoPerception
                                                                          Detector -> CatEstimator
                                                                                 |
                                                         CatObservation (play logic)   VideoHub (control app)
```

| Module | Dependencies | Role |
|---|---|---|
| `arstream.py` | stdlib | ARStream v1 parsing, reassembly, acknowledgments, VideoEnable frame, JPEG header check |
| `recording.py` | stdlib | clip writer and reader (`frames.mjpeg` + `index.jsonl`), raw `.mjpeg` and JPEG-folder input |
| `vision.py` | stdlib | `CatObservation` contract, `Detection`, `CameraModel`, `CatEstimator`, `VideoPerception`, `AnnotationDetector` |
| `video_hub.py` | stdlib | latest JPEG, detection message and MJPEG multipart chunks for the control app |
| `synthetic.py` | stdlib | baseline grayscale JPEG encoder and a toy scene with a cat-like blob |
| `fake_camera.py` | stdlib | fake robot that streams JPEGs over ARStream, with seeded fragment loss |
| `video.py` | stdlib | CLI: `simulate` (default), `record --live`, `analyze`, `fetch-model` |
| `detectors_cv.py` | OpenCV 4.x, NumPy | optional pixel detectors: Haar cat face, YOLOX-Nano |

## Stream format (verified from references, not on hardware)

- Fragments arrive as ARNetwork frames of type 3 (DATA_LOW_LATENCY) on buffer 125. Each payload begins with a packed little-endian header: frame number u16, flags u8 (bit 0 = flush frame), fragment index u8, fragments per frame u8. The rest is a slice of one JPEG.
- The controller acknowledges on buffer 13 with an ARNetwork DATA frame: frame number u16, then the high 64 bits, then the low 64 bits of a 128-bit received-fragment field. On a new frame number, bits at and above the fragment count are pre-set, as in `ARSTREAM_Reader`.
- A frame is delivered when every fragment has arrived. A frame that is still incomplete when the next frame number starts is dropped and counted.
- `MediaStreaming.VideoEnable` is project 3, class 18, command 0 with a u8 argument. It is sent as DATA_WITH_ACK on buffer 11 and only toggles the stream. `MediaStreamingState.VideoEnableChanged` (class 19) reports 0 enabled, 1 disabled or 2 error.
- ARStream v1 has no capture timestamp. `captured_at` is the host monotonic time of a frame's first fragment, so it lags the exposure by an unmeasured delay.

References: [libARStream ARSTREAM_NetworkHeaders.h and ARSTREAM_Reader.c at 34a4b21](https://github.com/Parrot-Developers/libARStream/tree/34a4b21ee105237b52e372eba53c5d309df79f8c/Sources) (BSD-3-Clause, Parrot 2014), [node-sumo lib/sumo.js at c619bd6](https://github.com/alronz/node-sumo/blob/c619bd6e9e523dfa93901fba20977b9cea374aa3/lib/sumo.js) (MIT), and [arsdk-xml jpsumo.xml at 6faa468](https://github.com/Parrot-Developers/arsdk-xml/blob/6faa46898d94fa207fd1b039643d356d14b7db42/xml/jpsumo.xml) (BSD-3-Clause). No upstream code is vendored.

Unknown until a bench session: real resolution (640x480 is the usual figure), frame rate, fragment size, whether the robot streams without a fresh VideoEnable, whether it retransmits unacknowledged fragments, and camera field of view.

## Observation contract

The pipeline emits `tiri_parrot.perception.CatObservation` (play logic, `docs/PLAY.md`) with `source="front-camera"`; it serializes with `to_dict()` as schema 1. `observed_at` is capture time on the monotonic clock. `latest(now)` never refreshes timestamps.

Rules the estimator applies:

- A cat detection at or above 0.4 confidence makes `detected=True` on that frame. Appearance is never debounced.
- `detected=False` needs three consecutive judged frames without a cat. Its confidence is the detector's `absence_confidence`. Before that, the observation is `detected=None`.
- A frame the detector cannot judge (decode failure, unlabeled frame, detector exception) gives `detected=None` and resets the speed estimate.
- With several cats, the nearest is reported.
- `closing_speed_mps` is a smoothed frame-to-frame distance change and stays null until two differences exist.
- `source` is always `front-camera`. The play logic treats a front-camera `detected=False` as unknown, because the camera sees only a forward cone.

Geometry is a pinhole model. Bearing comes from the box centre and the horizontal field of view (placeholder 70 degrees). With `retreat_reverse=True` (the robot backs away, camera facing the cat) a centred cat has retreat bearing 0. Distance is `focal_px * cat_height_m / box_height_px` with an assumed 0.25 m cat height. A box touching the top or bottom edge is truncated: the reported distance becomes that of a frame-filling cat (an upper bound) and confidence is scaled by 0.8. Expect tens of percent of distance error until the camera is calibrated and the cat-height assumption is checked against Tiri.

## Detectors

| Name | Needs | Notes |
|---|---|---|
| `annotations` | stdlib | replays JSONL labels: `{"frame": i, "objects": [{"label": "cat", "bbox": [x, y, w, h], "confidence": 1.0}]}` or `{"t": seconds, ...}`. Unlabeled frames are unknown. |
| `haar` | OpenCV 4.x | bundled frontal cat-face cascade, no download. Faces only, so absence confidence is 0.3 and its "no cat" always stops the play logic. Box height assumed 0.08 m for distance. |
| `yolox` | OpenCV 4.x, NumPy, weights | YOLOX-Nano COCO (Apache-2.0, [Megvii-BaseDetection/YOLOX release 0.1.1rc0](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0)), 416x416 input, COCO class 15. Weights 3.6 MB, sha256 `c789161e...0b7d`, fetched into `local/models`. Absence confidence 0.7 is a placeholder. |

Why these: the core must stay stdlib-only and CI offline, so pixel work is isolated in one module that nothing else imports. OpenCV's `cv2.dnn` runs ONNX models on a laptop CPU without PyTorch. YOLOX is permissively licensed (Ultralytics YOLO models are AGPL) and its nano model is small. The Haar cascade gives a zero-download fallback. OpenCV 5 wheels dropped the cascades, so the requirement pins 4.x.

Local check, 2026-12-12: YOLOX-Nano found the cat in all three public sample photos (confidence 0.58 to 0.77) and nothing in the synthetic empty scene. The Haar cascade found the one frontal face and missed the other two cats. Public photos are not robot footage. Real tuning needs labelled clips from the robot's camera at floor height.

## Usage

```sh
python -m tiri_parrot.video                                   # offline simulation summary
python -m tiri_parrot.video simulate --observations            # plus every observation as JSONL
python -m tiri_parrot.video simulate --record local/recordings/sim1
python -m tiri_parrot.video analyze local/recordings/sim1 --labels labels.jsonl
pip install -r requirements-vision.txt
python -m tiri_parrot.video fetch-model
python -m tiri_parrot.video analyze <clip-or-jpeg-folder> --detector yolox [--hfov 70 --cat-height 0.25]
```

Live capture, for a supervised bench session only (robot on a stand, cat absent):

```sh
python -m tiri_parrot.video record --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 10
python -m tiri_parrot.video record --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 10 --enable-stream
```

The live path reuses the bench `UdpLink`: TCP discovery, one read-only AllStates request, ping replies, event acknowledgments, stream acknowledgments and, with `--enable-stream`, up to three VideoEnable(1) sends until acknowledged. It sends no PCMD. Clips go to `local/recordings` (git-ignored). Clips can show the home and people; never commit them. Recording stops at 9000 frames or 512 MB. A run with zero frames is inconclusive.

## Control app hook

`video_hub.VideoHub` is thread-safe. `VideoPerception(detector, hub=hub)` publishes every frame. The server calls `latest_frame()` for `(frame_epoch, jpeg)`, `latest_detection_message()` for the WebSocket message `{"type": "detection", "t", "frame_t", "objects": [{"label", "confidence", "bbox", "distance_m"}]}`, or serves `mjpeg_chunks()` with `CONTENT_TYPE`.
