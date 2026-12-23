# Live simulator

A real camera watches the cat, a virtual robot reacts on the laptop screen. It exists to try cat recognition and the play logic while the robot is waiting for parts. It can show the real robot's camera, but it cannot move the real robot. For step-by-step use with screenshots, see [SIM-GUIDE.md](SIM-GUIDE.md).

On Windows, double-click `sim.cmd` to update, rebuild and restart it. The same by hand:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1          # Windows; the first run installs and downloads
powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1 -Phone   # plus the iPhone camera page
```

On Linux or macOS: `pip install -r requirements-sim.txt`, `python -m tiri_parrot.video fetch-model --name rtdetr`, `cd ui && npm ci && npm run build`, then `python -m tiri_parrot.live_sim --phone --open`.

## How it fits together

```
iPhone, laptop or robot camera, a video file or a recording
      | JPEG, 640 wide (1280 with the Parrot camera or while recording), one at a time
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
| The real robot's camera | Switch the robot on, join its Wi-Fi with the laptop, choose "Parrot robot" and press **Connect** | See [below](#the-real-robots-camera). Tested with a simulated robot only. |
| Video file | "Video file" | Repeatable: the same clip for every model. |

With `-Phone` the laptop listens on port 8771 on the home network. That listener serves only the camera page and accepts pictures only with the key in the QR code, which changes at every start. Windows Firewall asks once; allow private networks. The simulator page itself answers only on the laptop. Pictures stay on the home network. Keep the phone page and the simulator tab in front: browsers slow down hidden pages.

## The real robot's camera

`robot_camera.py` opens the same session as `video record --live` and feeds the pictures to the simulator. The robot on the screen stays virtual, and **Play** moves only that one.

- **It cannot drive.** The connection lets through answers to pings and events, stream acknowledgments and the command that switches the video stream on. It refuses every other frame, wheel commands included, and a test checks that.
- **When it connects:** only after **Connect**. Choosing another camera disconnects. After 3 s of silence it says so and tries again every 3 s.
- **Network:** it expects the robot at 192.168.2.1 and finds the laptop's own address there. It connects only if that address is in the robot's network. Override with `--robot-ip` and `--robot-bind`. A second Wi-Fi adapter keeps the laptop online at home, which the iPhone page and downloads need.
- **Lens:** the robot has its own "Camera view" value (70°, an estimate) and "The camera is" choice, kept apart from those of your other cameras. The **Parrot camera** switch is off and locked, because the pictures are already the robot's.
- **Age:** counts from the arrival of a picture's first piece, as in the robot code. The delay before that is unknown.
- **Recording:** only with **Record**. Such a recording is what the Parrot camera estimates need for a check.
- **Not known until a real robot has answered:** whether its pictures come at all, their size and rate, and how long the battery lasts while streaming. On 2026-12-12 it fell from 58 % to 38 % in about four minutes of a bench session with the wheels still.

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

Presets are daylight, lamp light and dim evening; every value can be changed on the Recognition tab.

About once a second the same model also looks at the clean version of the same picture. Both are shown side by side with a running score, so the cost of the worse camera is a number. This takes at most a fifth of the recognition time.

- Hold the phone sideways. The robot's picture is wide, and an upright phone leaves black sides.
- Put the phone on the floor, lens about 10 cm up. No filter can imitate the low angle.
- Set your own camera's view on the Recognition tab first (about 65° for the normal iPhone lens), otherwise the cat gets the wrong size.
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
3. Compare models. RF-DETR Nano and RT-DETR find far more cats, YOLOX is faster. In poor light RF-DETR Nano is clearly the best (docs/RECOGNITION.md).
4. Press **Correct**, **Missed the cat** or **Not a cat**. The picture and what the model said go to `local/sim/marks` (never committed) for later tuning. With the Parrot camera on, the clean picture is saved next to it.
5. Press **Play** and watch the decision.

## Record, replay, compare

Video from the iPhone page is recorded by itself from start to stop (`auto_record`, on by default). Other cameras are stored only after **Record** (top right). While it runs, a red "Recording" sign with time and size stays on the page, and the iPhone page says so too. Only pictures, results and decisions are stored, never sound.

- **What is stored:** the original camera pictures, before the Parrot camera spoils them, with the time each arrived; what the model found in each picture it analysed; what the robot decided; the log; every settings change. Everything stays in `local/sim/recordings` on the laptop, which git ignores. While recording, the page sends pictures up to 1280 wide so that the Parrot camera can be tried on them later; the iPhone page asks its camera for 640 x 480 unless you choose **Sharper**. A test recording at 1280 x 720 took about 4 GB an hour, one at 640 x 480 about 2.4 GB.
- **Parts and expiry:** a recording is cut into parts of 30 seconds, and each part expires by itself.

| Part | Lasts | Change it |
|---|---|---|
| recorded by itself, marked by the simulator or not | 1 day | "How long recordings last" |
| ordinary | 7 days | same place |
| marked by the simulator as unusual | 30 days | same place |
| kept by you | until you delete it | **Keep this moment** or **Keep all of it** while recording, **Keep** in the list, or a verdict button |

- **What counts as unusual:** the cat caught the robot, play stopped because the cat was lost, a fast approach (1 m/s or more on three results in a row), two tracked cats, recognition flickering between cat and no cat, recognition failing. The thresholds are first guesses. A mark also covers the 10 seconds before and 5 seconds after, so it can hold on to the neighbouring part.
- **Disk space:** at most 20 GB by default. When that is full the oldest ordinary parts go first, then the oldest marked ones. Parts you kept are never removed; if they alone fill the space, or less than 2 GB is free on the disk, recording stops and says so.
- **Replay** plays the pictures into the simulator at their original pace with your current settings, so you can change something and watch the same scene again. Field of view, cat height and camera position come from the recording. A verdict given during a replay is stored with the recording.
- **Player:** shows every stored picture with the result each model gave for exactly that picture, and whether it was analysed live. See [SIM-GUIDE.md](SIM-GUIDE.md#9-look-at-a-recording).
- **Why?** (`sim_why.py`) asks all three models about one picture again, down to 5 % confidence and with all 80 COCO classes, then tries changed versions of it. **Find reasons** does this for the misses of one result and stores `why-<run>.json` in each part. The order of the rules that pick one reason is in `sim_why.cause`; the limits there (dark, small, how much a change must help) are estimates, not measured on Tiri. With the Parrot camera the degraded picture is made again, with other noise than the live one.
- **Run recognition again** runs the simulator's own code on a virtual clock with another model and stores results, decisions and log as `run-<model>-<settings>.jsonl` in each part, in the same form as the live `trace.jsonl`. "Every picture" analyses all of them as if recognition took no time; "at live speed" skips pictures while the model is busy, with its time measured on this computer. "As set on the page now" also takes your other settings, but keeps the recording's field of view, cat height and camera position. With the Parrot camera on, boxes are stored for their place on the original picture.

- **Try other recognition rules** judges the stored finds of a result again with other rules ([RECOGNITION.md](RECOGNITION.md)). No model runs, so it takes a moment. It works from the boxes stored since 20 % confidence. Recordings made before package 0.15.0 hold no brightness and no other things in the picture, so rules that need them do nothing there; run the model again for those.

The recorded cat does not react to the robot in a rerun. Recognition numbers are a fair comparison; the robot's moves only show how it would have begun. A live run and "every picture" analyse different pictures, so compare two models with two reruns of the same kind.

The marked pictures in `local/sim/marks` are separate and do not expire.

### As test data

Reruns and a comparison of any setting also work on the command line. `compare` uses the marks **Correct**, **Missed the cat** and **Not a cat** as the answer key, and `--detect-ms` fixes the recognition time so the result does not depend on how busy the computer is:

```powershell
.venv\Scripts\python.exe -m tiri_parrot.sim_replay list
.venv\Scripts\python.exe -m tiri_parrot.sim_replay rerun r-20261222-031500 yolox-nano
.venv\Scripts\python.exe -m tiri_parrot.sim_replay rules r-20261222-031500 Flexible
.venv\Scripts\python.exe -m tiri_parrot.sim_replay compare r-20261222-031500 --set detector=yolox-nano --set parrot=true --detect-ms 150 --json report.json
.venv\Scripts\python.exe -m tiri_parrot.sim_replay keep r-20261222-031500-004
```

Each part is also an ordinary clip folder (`recording.py`), so `python -m tiri_parrot.video analyze local/sim/recordings/<part>` reads it. In Python, `sim_replay.simulate()` returns every result and decision for a list of pictures. Never commit recordings: they show the home.

## Where it is kinder than the robot

- The gate rejects results older than 0.25 s. The simulator defaults to 1.0 s, because a slow model would otherwise stop play all the time. The Recognition tab shows how often the real limit would have been broken.
- After a stop it starts a new session by itself ("Start again after a stop"), and after a catch it rearms by itself. The real robot needs the owner for both.
- "Owner holds play", link, battery and path are switches, not real inputs.
- Result age counts from the picture's arrival at the laptop, so camera and Wi-Fi delay is not included.

A stop when the cat leaves the picture is correct behavior: the robot's own eyes cannot tell "no cat" from "cat beside me". The "watching the whole room" option allows "no cat", but losing a track still passes through a few "cannot tell" frames, which stop play first.

## Microphone and sound

The page shows the sound level and marks loud sounds in the log. The robot does not react to sound and audio never leaves the page. "Robot sounds from this laptop" plays the prey sounds the robot would make, off by default.

## Not verified yet

Webcam apps (Camo, Iriun, DroidCam). Safari on Andrey's iPhone delivered 330 pictures on 2026-12-22 (640x360, landscape, RT-DETR about 132 ms each); 47.5 % of the readings in the last seconds of that video were older than 0.25 s, and the cause has not been measured. Recognition alone takes there (i9-13900H, median of 20 runs at 640x480): RT-DETR 112 ms, YOLOX-Tiny 42 ms, YOLOX-Nano 20 ms. Tested so far in Chromium with a real cat clip as a fake camera. Automatic recording and the 640 x 480, 15 pictures a second request have not been tried on a real iPhone; Safari picks the nearest format it has, and the phone page shows what it got.

## Next steps

1. Meow and purr recognition from the microphone, shown first and only then used by the play logic.
2. Telling Tiri from other cats and people, from marked pictures.
3. Use kept recordings of Tiri to choose the model and thresholds.
