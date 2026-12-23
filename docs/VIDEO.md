# Video stream and cat observations

Status 2026-12-20: offline only. Every frame so far is synthetic or a public sample photo used for a local check. No frame has been received from the physical robot. Multi-frame tracking (`tracking.py`) is the default estimator since Python package 0.8.0.

## Pipeline

```
robot buffer 125 --ARStream fragments--> arstream.FrameAssembler --JPEG Frame--> recording.ClipWriter (optional)
                                              |                                    |
                                   acks on buffer 13                     vision.VideoPerception
                                                                   Detector -> TrackingEstimator
                                                                                 |
                                                         CatObservation (play logic)   VideoHub (control app)
```

| Module | Dependencies | Role |
|---|---|---|
| `arstream.py` | stdlib | ARStream v1 parsing, reassembly, acknowledgments, VideoEnable frame, JPEG header check |
| `recording.py` | stdlib | clip writer and reader (`frames.mjpeg` + `index.jsonl`), raw `.mjpeg` and JPEG-folder input |
| `vision.py` | stdlib | `CatObservation` contract, `Detection`, `CameraModel`, per-frame `CatEstimator`, `VideoPerception`, `AnnotationDetector` |
| `tracking.py` | stdlib | `TrackingEstimator`: tracks with ids, alpha-beta filtered box and distance, coasting, gating (default) |
| `recognition.py`, `plugins.py` | stdlib | optional rules that move the 60 % limit for one picture, `RuledEstimator`, saved settings, see [RECOGNITION.md](RECOGNITION.md) |
| `vision_eval.py` | stdlib | synthetic scenarios, `NoisyDetector`, `evaluate`/`compare` scoring as the play logic sees it |
| `video_hub.py` | stdlib | latest JPEG, detection message and MJPEG multipart chunks for the control app |
| `synthetic.py` | stdlib | baseline grayscale JPEG encoder and a toy scene with a cat-like blob |
| `fake_camera.py` | stdlib | fake robot that streams JPEGs over ARStream, with seeded fragment loss |
| `robot_camera.py` | stdlib | keeps a camera-only connection to the robot for the live simulator ([LIVE-SIM.md](LIVE-SIM.md#the-real-robots-camera)) |
| `video.py` | stdlib | CLI: `simulate` (default), `record --live`, `analyze`, `fetch-model` |
| `detectors_cv.py` | OpenCV 4.x, NumPy | optional pixel detectors (Haar cat face, YOLOX-Nano), video-file input, annotated overlay video |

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

Rules both estimators apply (the tracking estimator adds the ones in the next section):

- A cat detection at or above 0.4 confidence makes `detected=True` on that frame. Appearance is never debounced.
- `detected=False` needs three consecutive judged frames without a cat. Its confidence is the detector's `absence_confidence`. Before that, the observation is `detected=None`.
- A frame the detector cannot judge (decode failure, unlabeled frame, detector exception) gives `detected=None` and resets the speed estimate.
- With several cats, the nearest is reported.
- `closing_speed_mps` stays null until two frame-to-frame differences exist. The per-frame estimator smooths raw differences of whichever cat is nearest; the tracker uses one track's filtered range rate.
- `source` is always `front-camera`. The play logic treats a front-camera `detected=False` as unknown, because the camera sees only a forward cone.

Geometry is a pinhole model. Bearing comes from the box centre and the horizontal field of view (placeholder 70 degrees). With `retreat_reverse=True` (the robot backs away, camera facing the cat) a centred cat has retreat bearing 0. Distance is `focal_px * cat_height_m / box_height_px` with an assumed 0.25 m cat height. A box touching the top or bottom edge is truncated: the reported distance becomes that of a frame-filling cat (an upper bound) and confidence is scaled by 0.8. Expect tens of percent of distance error until the camera is calibrated and the cat-height assumption is checked against Tiri.

## Tracking

`tracking.TrackingEstimator` is a drop-in replacement for `CatEstimator` (same `update()` signature, same observation contract) and is the default in `VideoPerception`, `analyze` and the CLI. `--estimator per-frame` keeps the old behaviour.

- **Association.** Each frame, detections are matched greedily to tracks by IoU with the predicted box, or by centre distance for small fast boxes. A match also needs the box height within 1.6x of the prediction, so a stray box cannot drag a track's distance.
- **Filtering.** Box (x, y, w, h) and distance each run through an alpha-beta filter (a steady-state constant-velocity Kalman filter). Closing speed is minus the range rate, reported once a track has 3 hits.
- **Weak detections.** Boxes from 0.2 to 0.4 confidence can extend a track but never start one. YOLOX now returns boxes from 0.2 for this reason.
- **Track confidence.** A track that keeps being hit gains confidence (noisy-OR, past evidence weighted 0.7, capped at 0.95). A track on its first frame reports the detection's own confidence. With the defaults a cat scored 0.6 every frame settles near 0.83, one scored 0.4 near 0.69. These numbers are uncalibrated.
- **Coasting.** A track with no match is kept for up to 0.4 s. Its observation stays `detected=True` with confidence halving every 0.2 s since the last hit (at 15 fps one missed frame stays above the play logic's 0.6, two do not), and its distance is held, never farther than the last measurement and never extrapolated.
- **Target.** The nearest track is reported. Because speed belongs to one track, a second cat walking in no longer creates a fake closing speed.
- **Unknown frames.** A frame the detector cannot judge gives `detected=None`; tracks are kept but not updated, so they age out.
- **No cat.** `detected=False` needs no live track and 3 consecutive judged frames without a cat detection, so it comes at least 0.4 s after the last sighting.
- The video panel now shows tracked boxes (filtered, with `track_id`) instead of raw detector boxes. `track_id` is an added optional field of the detection message; the observation schema is unchanged (1).

### Offline evaluation

`python -m tiri_parrot.video evaluate` runs four synthetic scenarios (approach, crossing, retreat, two-cats; 45 frames at 15 fps, 320x240) through a seeded noisy detector (15 % misses in bursts, 5 % box jitter, confidence 0.62 +- 0.12, 5 % stray boxes at about 0.42) and scores both estimators the way the play logic sees them: "present" means `perception.classify` says present at confidence 0.6. Mean of 20 seeds, 2026-12-20:

| Scenario | Estimator | Present while cat in view | Present/not flips | Distance error | Worst p95 reported farther | Speed error (m/s) |
|---|---|---|---|---|---|---|
| approach | per-frame | 46 % | 21.1 | 4.2 % | 14 % | 0.57 |
| approach | tracking | 84 % | 5.2 | 3.4 % | 12 % | 0.17 |
| crossing | per-frame | 43 % | 19.0 | 3.9 % | 16 % | 0.42 |
| crossing | tracking | 87 % | 6.0 | 2.7 % | 11 % | 0.12 |
| retreat | per-frame | 43 % | 19.0 | 3.9 % | 16 % | 0.42 |
| retreat | tracking | 83 % | 5.8 | 7.1 % | 20 % | 0.33 |
| two-cats | per-frame | 54 % | 21.4 | 17.3 % | 138 % | 1.54 |
| two-cats | tracking | 87 % | 6.8 | 3.5 % | 18 % | 0.14 |

Cost: in the approach scenario the tracker reports a cat on 8.6 % of the frames after it has left the view (the coast window), against 0.7 % for the per-frame estimator. That errs toward "cat present", which never lets the robot move toward an unseen cat. In the retreat scenario (fast approach, pause, back off) the filter lags and overshoots, so distance error is higher there. The noise model is a guess; these figures rank the estimators, they do not predict robot performance.

### Real video (2026-12-20)

`python -m tiri_parrot.video analyze cat.mp4 --detector rtdetr --overlay local/overlay.mp4 --summary` reads any file OpenCV opens (downscaled to 640 wide and re-encoded as JPEG, as the robot would send), runs a detector plus the tracker and writes an annotated copy with track ids, distances and the observation line. `--tracks` prints per-frame track lists.

Clips used (downloaded into the container only, never committed; licences do not allow redistribution):

- 128 clips from the Hugging Face dataset [Evave7/Cat_Videos](https://huggingface.co/datasets/Evave7/Cat_Videos) (no licence stated; the clips are watermarked stock previews), 8 per behaviour label for the 16 labels with at least 30 clips, seed 1. All 448x448 at 8 fps, 6 s each, 6139 frames. The labels describe behaviour, not whether a cat is in every frame, so a few clips have frames with no cat in view.
- Google's public sample bucket: `cloud-samples-data/video/cat.mp4` (one cat sitting, 372 frames) and `video/animals.mp4` (a zoo film: tigers, giraffes, elephants, sea lions, otters, deer, people, a cartoon fox; 2352 frames) as a false-alarm check.

Reproduce with `python scripts/eval_real_clips.py <clip dir> --detector rtdetr > results.jsonl` and `--summary results.jsonl`. Result on the 128 clips (frame-weighted; "usable" = the play logic would classify the observation as present at confidence 0.6):

| Detector | Frames with a cat box >= 0.4 | Usable, per-frame estimator | Usable, tracking | Present/not flips per 6 s clip (tracking) | CPU time per frame |
|---|---|---|---|---|---|
| YOLOX-Nano | 32 % | 15 % | 34 % | 3.7 | 24 ms |
| YOLOX-Tiny | 45 % | 30 % | 47 % | 3.7 | 47 ms |
| YOLOX-S | 52 % | 38 % | 52 % (tracker before the fix below) | 4.9 | 149 ms |
| RT-DETRv2 R18 | 74 % | 56 % | 75 % | 3.3 | 155 ms |

Frame times: one process on the 4-core cloud container, 640x360 frames, decode included; the laptop and the HA box will differ. RT-DETR at 155 ms is about 6 frames a second. YOLOX-S is not offered: as slow as RT-DETR and far weaker. A spot check of 24 random frames where YOLOX-Tiny found nothing showed a clearly visible cat in about 20 of them, so the missing share is mostly detector misses, not empty frames. Watermarks and low light hurt every model.

What the real clips changed in the tracker: detectors often add a second, partial box on a cat they already found (RT-DETR on lying cats). The nearer partial box became the target and its weak confidence made the observation unusable. Tracks that mostly overlap the target (70 % of the smaller box) now count as the same cat: nearest distance, strongest confidence. On one lying-cat clip this took usable frames from 26 to 44 of 48; over the 128 clips with RT-DETR, from 68 % to 75 %, with fewer flips (4.3 to 3.3 per clip).

False alarms on the zoo film (RT-DETR plus tracking, 2352 frames): usable "cat" on 175 frames. Most are tigers, which COCO has no class for and which are fine to call cats here. The rest, about 19 frames (1 % of the non-tiger footage) in bursts of 1 to 7 frames: a warthog close up, a sea lion, an otter in a tube, a hand on a bucket, one frame of a cartoon fox. YOLOX-Nano flagged tigers only. A false cat makes the play logic hold or retreat, never chase.

Sitting cat (`cat.mp4`, YOLOX-Nano): one track for all 372 frames, usable on every frame. Distances are meaningless here (the camera is not the robot's), but on a still cat the reported closing speed had a spread of 0.07 m/s with 14 of 370 frames above 0.2 m/s, which is the noise floor the play logic's speed thresholds see from box jitter.

Recommendation: use `rtdetr` where the CPU allows (the laptop for bench sessions), `yolox` where it does not. Nothing here is robot footage: the robot's camera sits at floor height, at about 640x480 and an unknown frame rate.

## Detectors

| Name | Needs | Notes |
|---|---|---|
| `annotations` | stdlib | replays JSONL labels: `{"frame": i, "objects": [{"label": "cat", "bbox": [x, y, w, h], "confidence": 1.0}]}` or `{"t": seconds, ...}`. Unlabeled frames are unknown. |
| `haar` | OpenCV 4.x | bundled frontal cat-face cascade, no download. Faces only, so absence confidence is 0.3 and its "no cat" always stops the play logic. Box height assumed 0.08 m for distance. |
| `rtdetr` | OpenCV 4.x, NumPy, onnxruntime, weights | RT-DETRv2 R18 COCO (Apache-2.0, [PekingU/rtdetr_v2_r18vd](https://huggingface.co/PekingU/rtdetr_v2_r18vd), ONNX from [onnx-community/rtdetr_v2_r18vd-ONNX](https://huggingface.co/onnx-community/rtdetr_v2_r18vd-ONNX) at revision `936f90b6`), 640x640 stretched RGB input, sigmoid scores, boxes from 0.2. 81 MB, sha256 `583a236a...e7e2`; `fetch-model --name rtdetr`. Best recall on real cat video, about 10x slower than YOLOX-Nano. |
| `rfdetr-nano` | OpenCV 4.x, NumPy, onnxruntime, weights | RF-DETR Nano COCO (Apache-2.0, [roboflow/rf-detr](https://github.com/roboflow/rf-detr), ONNX from [onnx-community/rfdetr_nano-ONNX](https://huggingface.co/onnx-community/rfdetr_nano-ONNX) at revision `eae21cee`), 384x384 stretched RGB input with ImageNet normalisation, sigmoid scores, boxes from 0.2. 108 MB, sha256 `9cbac6b1...7fee`; `fetch-model --name rfdetr-nano`. |
| `yolox-tiny` | OpenCV 4.x, NumPy, weights | YOLOX-Tiny, same release and decoding as YOLOX-Nano, 20 MB, sha256 `427cc366...b0f7`; `fetch-model --name yolox-tiny`. |
| `yolox` | OpenCV 4.x, NumPy, weights | returns boxes from score 0.2 (the estimators start a cat at 0.4). YOLOX-Nano COCO (Apache-2.0, [Megvii-BaseDetection/YOLOX release 0.1.1rc0](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0)), 416x416 input, COCO class 15. Weights 3.6 MB, sha256 `c789161e...0b7d`, fetched into `local/models`. Absence confidence 0.7 is a placeholder. |

Why these: the core must stay stdlib-only and CI offline, so pixel work is isolated in one module that nothing else imports. OpenCV's `cv2.dnn` runs ONNX models on a laptop CPU without PyTorch. YOLOX is permissively licensed (Ultralytics YOLO models are AGPL) and its nano model is small. The Haar cascade gives a zero-download fallback. OpenCV 5 wheels dropped the cascades, so the requirement pins 4.x.

### Intel graphics

`pip install -r requirements-openvino.txt` and the environment variable `TIRI_VISION_DEVICE=intel-graphics` run `rtdetr` and `rfdetr-nano` on the Intel graphics of the computer, through OpenVINO (Apache-2.0). `scripts/run-sim.ps1 -IntelGraphics` does both. Without a usable one the processor is used and a line says so. OpenVINO's usage statistics are switched off by `opt_in_out --opt_out`, which the script runs.

Measured on the laptop (i9-13900H, Iris Xe, OpenVINO 2026.5.1, on mains) on 2026-12-23, median of 60 runs, the model alone:

| Model | onnxruntime, processor | OpenVINO, processor | Intel graphics, full precision (used) | Intel graphics, half precision |
|---|---|---|---|---|
| RT-DETR | 103 ms | 97 ms | 52 ms | 32 ms |
| RF-DETR Nano | 60 ms | 56 ms | 44 ms | 31 ms |

Full precision gave the same confidences as the processor. Half precision moved one dark picture by 1.7 points with RF-DETR Nano; it is left out until its effect on many pictures is known. The first start of a model takes 10 to 27 s, later ones 1 to 2 s. When another program uses the same graphics (20 to 50 % busy), the gain shrinks: a whole detection with RF-DETR Nano took 80 to 88 ms against 100 to 127 ms on the processor, and RT-DETR was faster in one of two rounds only.

Local check, 2026-12-12: YOLOX-Nano found the cat in all three public sample photos (confidence 0.58 to 0.77) and nothing in the synthetic empty scene. The Haar cascade found the one frontal face and missed the other two cats. Public photos are not robot footage. Real tuning needs labelled clips from the robot's camera at floor height.

## Usage

```sh
python -m tiri_parrot.video                                   # offline simulation summary
python -m tiri_parrot.video simulate --observations            # plus every observation as JSONL
python -m tiri_parrot.video simulate --record local/recordings/sim1
python -m tiri_parrot.video analyze local/recordings/sim1 --labels labels.jsonl
pip install -r requirements-vision.txt
python -m tiri_parrot.video fetch-model                        # or --name yolox-tiny / rtdetr
python -m tiri_parrot.video analyze <clip-or-jpeg-folder> --detector yolox [--hfov 70 --cat-height 0.25]
python -m tiri_parrot.video analyze cat.mp4 --detector yolox --overlay local/overlay.mp4 --summary
python -m tiri_parrot.video analyze <clip> --detector yolox --tracks         # per-frame track lists
python -m tiri_parrot.video analyze <clip> --detector rtdetr --summary --rules Flexible   # or a file saved by the simulator
python -m tiri_parrot.video evaluate [--scenario two-cats --seeds 20 --miss 0.15 --false-positive 0.05]
```

Live capture, for a supervised bench session only (robot on a stand, cat absent):

```sh
python -m tiri_parrot.video record --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 10
python -m tiri_parrot.video record --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 10 --enable-stream
```

The live path reuses the bench `UdpLink`: TCP discovery, one read-only AllStates request, ping replies, event acknowledgments, stream acknowledgments and, with `--enable-stream`, up to three VideoEnable(1) sends until acknowledged. It sends no PCMD. Clips go to `local/recordings` (git-ignored). Clips can show the home and people; never commit them. Recording stops at 9000 frames or 512 MB. A run with zero frames is inconclusive.

## Control app hook

`video_hub.VideoHub` is thread-safe. `VideoPerception(detector, hub=hub)` publishes every frame. The server calls `latest_frame()` for `(frame_epoch, jpeg)`, `latest_detection_message()` for the WebSocket message `{"type": "detection", "t", "frame_t", "objects": [{"label", "confidence", "bbox", "distance_m"}]}`, or serves `mjpeg_chunks()` with `CONTENT_TYPE`.
