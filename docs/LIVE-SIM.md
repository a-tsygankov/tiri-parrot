# Live simulator

A real camera watches the cat, a virtual robot reacts on the laptop screen. It exists to try cat recognition and the play logic while the robot is waiting for parts. There is no code path to a robot in it. For step-by-step use with screenshots, see [SIM-GUIDE.md](SIM-GUIDE.md).

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1          # Windows; the first run installs and downloads
powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1 -Phone   # plus the iPhone camera page
```

On Linux or macOS: `pip install -r requirements-sim.txt`, `python -m tiri_parrot.video fetch-model --name rtdetr`, `cd ui && npm ci && npm run build`, then `python -m tiri_parrot.live_sim --phone --open`.

## How it fits together

```
iPhone or laptop camera, or a video file
      | JPEG, at most 640 wide, one at a time
      v
live_sim.py on the laptop:  detector -> TrackingEstimator -> PlaySession and its safety gate -> virtual robot
      | whole state, 10 times a second
      v
browser page (TypeScript):  picture with boxes, top view, stages, winning rule, gate checks, last minute
```

Recognition, tracking, play logic and gate are the modules the robot uses (`detectors_cv`, `tracking`, `play`), unchanged. Only the camera and the robot are swapped. The robot's virtual retreat is added to the measured distance, so running away really gains distance; the camera itself does not move.

## Camera choices

| Source | How | Notes |
|---|---|---|
| iPhone as a webcam | Install a webcam app on the phone and its companion on the laptop (Camo, Iriun or DroidCam), then pick it under "Camera on this laptop" | Works over USB or Wi-Fi depending on the app. No certificate step. |
| iPhone in Safari | Start with `-Phone`, scan the QR code, accept the certificate warning, tap Start camera | No app. Safari allows the camera only on HTTPS pages, so the laptop makes its own certificate in `local/sim`. |
| Laptop webcam | "Camera on this laptop" | Quickest first try. |
| Video file | "Video file" | Repeatable: the same clip for every model. |

With `-Phone` the laptop listens on port 8771 on the home network. That listener serves only the camera page and accepts pictures only with the key in the QR code, which changes at every start. Windows Firewall asks once; allow private networks. The simulator page itself answers only on the laptop. Pictures stay on the home network. Keep the phone page and the simulator tab in front: browsers slow down hidden pages.

## Parrot camera

An iPhone picture flatters the recognition. The **Parrot camera** switch turns each picture into something like what the robot would send, before recognition sees it. Play then runs on the poor picture.

| Step | What it does | Lamp light | Basis |
|---|---|---|---|
| View | shows the scene at the robot's field of view; if your camera sees less, the edges stay black so the cat keeps its real size in pixels | 70° | estimate; published only as "wide angle" |
| Resolution | 640 x 480, slightly soft | fixed | [New Atlas](https://newatlas.com/review-parrot-jumping-sumo-minidrone/34527/), [Pocket-lint](https://www.pocket-lint.com/parenting/reviews/parrot/131177-parrot-jumping-sumo-review/); [Trusted Reviews](https://www.trustedreviews.com/parrot-jumping-sumo-review) says 320 x 240 |
| Motion blur | a streak, four times longer while the virtual robot drives | 2 px | estimate |
| Poor light | noise, flat contrast, warm colour cast | 0.35 of 1 | estimate |
| Compression | JPEG | quality 45 | JPEG frames are known from the stream format, the quality is an estimate |
| Wi-Fi | at most 15 pictures a second, delay, loss in bursts of about three | 120 ms, 5 % | 15 fps from the same reviews, the rest estimates |

Presets are daylight, lamp light and dim evening; every value can be changed under Settings.

About once a second the same model also looks at the clean version of the same picture. Both are shown side by side with a running score, so the cost of the worse camera is a number. This takes at most a fifth of the recognition time.

- Hold the phone sideways. The robot's picture is wide, and an upright phone leaves black sides.
- Put the phone on the floor, lens about 10 cm up. No filter can imitate the low angle.
- Set your own camera's view under Settings first (about 65° for the normal iPhone lens), otherwise the cat gets the wrong size.
- Wi-Fi delay does not count as age, here or in the robot code: ARStream frames carry no capture time, so both measure from arrival. The robot simply reacts late.
- Only a recording from the robot can confirm the estimates: `python -m tiri_parrot.video record --live` (docs/VIDEO.md).

### What it costs on real cat clips

Share of pictures usable for play (a tracked cat at 60 % or more), with the share where the model alone found a cat at 40 % or more in brackets. Measured on 2026-12-22 with `scripts/eval_real_clips.py --parrot PRESET` on stock clips, not robot footage.

| Picture | RT-DETR, 12 clips | YOLOX-Tiny, 24 clips |
|---|---|---|
| clean | 73 % (74 %) | 57 % (56 %) |
| daylight | 58 % (66 %) | 51 % (53 %) |
| lamp light | 57 % (68 %) | 46 % (49 %) |
| dim evening | 55 % (74 %) | 16 % (15 %) |

The RT-DETR clips are the first 12 of the 24, so compare down a column, not across. The clips have no frame labels, so a box on the wrong thing also counts as a cat; that may explain why RT-DETR finds as many in dim evening as on clean pictures, with less confidence.

## Trying recognition

1. Start a camera and check the boxes. Dashed white is what the model found on this frame, green is the tracked cat, yellow is another tracked cat.
2. Put the cat (or a printed or on-screen cat picture) at a known distance, whole body in view, and press **Set distance scale**. Without this, distance rests on a guessed field of view and a 0.25 m cat.
3. Compare models. RT-DETR finds far more cats, YOLOX is faster.
4. Press **Correct**, **Missed the cat** or **Not a cat**. The picture and what the model said go to `local/sim/marks` (never committed) for later tuning. With the Parrot camera on, the clean picture is saved next to it.
5. Press **Play** and watch the decision.

## Where it is kinder than the robot

- The gate rejects results older than 0.25 s. The simulator defaults to 1.0 s, because a slow model would otherwise stop play all the time. The Settings card shows how often the real limit would have been broken.
- After a stop it starts a new session by itself ("Start again after a stop"), and after a catch it rearms by itself. The real robot needs the owner for both.
- "Owner holds play", link, battery and path are switches, not real inputs.
- Result age counts from the picture's arrival at the laptop, so camera and Wi-Fi delay is not included.

A stop when the cat leaves the picture is correct behavior: the robot's own eyes cannot tell "no cat" from "cat beside me". The "watching the whole room" option allows "no cat", but losing a track still passes through a few "cannot tell" frames, which stop play first.

## Microphone and sound

The page shows the sound level and marks loud sounds in the log. The robot does not react to sound and audio never leaves the page. "Robot sounds from this laptop" plays the prey sounds the robot would make, off by default.

## Not verified yet

Webcam apps (Camo, Iriun, DroidCam). Safari on Andrey's iPhone delivered 330 pictures on 2026-12-22 (640x360, landscape, RT-DETR about 132 ms each); 47.5 % of the readings in the last seconds of that video were older than 0.25 s, and the cause has not been measured. Recognition alone takes there (i9-13900H, median of 20 runs at 640x480): RT-DETR 112 ms, YOLOX-Tiny 42 ms, YOLOX-Nano 20 ms. Tested so far in Chromium with a real cat clip as a fake camera.

## Next steps

1. Meow and purr recognition from the microphone, shown first and only then used by the play logic.
2. Telling Tiri from other cats and people, from marked pictures.
3. Record a session and replay it against changed settings.
