# How to use the live simulator

The simulator watches your cat through a real camera and shows on the laptop what the robot would do. The robot on the screen is virtual. Nothing here can move the real one, also when you use its camera.

![The simulator while the virtual robot runs away from an approaching cat](images/sim/overview.jpg)

The pictures in this guide show a printed cat photo in a drawn room. How the simulator works inside is in [LIVE-SIM.md](LIVE-SIM.md).

The page has four tabs. The line that says what is happening, **Play**/**Stop**, the red recording sign and the replay sign stay at the top on all of them, and everything keeps running while you look at another tab.

| Tab | What is there |
|---|---|
| **Live** | the camera, the virtual robot, and why it decided what it did |
| **Recognition** | the same camera picture next to the model, the camera's values and the distance scale |
| **Recordings** | the list, the player, comparing models and **Why?** |
| **Settings** | the game, sound, how long recordings last, and the language of the hints |

**What does this mean?** Rest the mouse on a button, setting, table header or status box, and a short hint explains it. Words with a dotted line under them have one too. With the keyboard, go to a control with Tab. On a touch screen, tap a word or hold a finger on a button. Esc closes the hint. For a list, the hint also explains its choices.

![The hint of the Game setting, in English and in Russian](images/sim/hints.png)

The hints are in English or Russian, following the browser at first. Change that, or switch them off, on the **Settings** tab under **Popup hints**.

## 1. Start it

You need Windows with Python 3.11 or newer and Node.js 22 or newer.

**The short way:** double-click `sim.cmd` in the project folder. It gets the newest version, rebuilds, stops the simulator if it was running, starts it with the iPhone page and opens the page. Do the same whenever you want to update or restart. It stops with a message while the simulator is recording. If another program uses port 8770, it takes the next free one and says so.

**By hand:** open PowerShell in the project folder and run one of these:

| You want to use | Command |
|---|---|
| the iPhone as the camera | `powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1 -Phone` |
| the laptop's camera or a video file | `powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1` |

The first start installs packages and downloads about 213 MB of recognition models. Add `-Small` to get only the small, fast model (4 MB). Add `-IntelGraphics` on a computer with Intel graphics: RT-DETR and RF-DETR Nano then answer sooner and leave the processor free.

The page opens by itself. If it doesn't, go to <http://127.0.0.1:8770>. Keep the PowerShell window open: closing it, or pressing Ctrl+C in it, stops the simulator. For Linux and macOS, see [LIVE-SIM.md](LIVE-SIM.md).

## 2. Choose a camera

Open **Live**. **Camera source** is under the picture. It folds away when the first picture arrives; click it to change the camera, to stop it, or to see the QR code again.

### iPhone in Safari

![The iPhone in Safari tab with the place where the QR code appears](images/sim/phone-qr.jpg)

1. Start the simulator with `-Phone`. If Windows Firewall asks, allow private networks.
2. Put the iPhone on the same Wi-Fi as the laptop.
3. Choose **iPhone in Safari** and scan the QR code with the iPhone's camera.
4. Safari warns about the certificate, because the laptop made it itself. Tap **Show Details**, then **visit this website**.
5. Tap **Start camera** and allow the camera.
6. Hold the phone sideways and keep the page open.

![The camera page on the iPhone while it sends pictures](images/sim/iphone.jpg)

The page asks for the smallest useful picture, 640 x 480 at 15 pictures a second, to save the phone's battery and the Wi-Fi. The robot's own camera has the same size. Under the button you see what the camera really delivers. Choose **Sharper** if the cat is far away. When you stop, the page lets go of the camera. The settings of the iPhone's own Camera app are never touched; a web page can't change them.

The page's version is at the bottom, and the laptop shows all versions under its title. If one of the pages is out of date, a yellow bar says so.

The QR code changes at every start of the simulator, so scan it again after a restart.

### Laptop camera or a webcam app

Choose **Camera on this laptop**, pick the camera and press **Start camera**. An iPhone running a webcam app (Camo, Iriun or DroidCam) should appear in the same list; these apps have not been tested yet.

### The robot's own camera

![The Parrot robot as the camera source, with its battery and lost pictures](images/sim/robot-camera.jpg)

1. Switch the robot on, and close other apps that use it.
2. Join the robot's Wi-Fi with the laptop. With a second Wi-Fi adapter the laptop stays online at home as well.
3. Choose **Parrot robot** and press **Connect**.

Below the button you see the pictures a second, how many were lost on the way, and the robot's battery. The simulator only watches: **Play** moves the robot on the screen, never the real one. The **Parrot camera** switch is locked, because these pictures are already the robot's. Press **Record** to keep what it saw.

This was tested with a simulated robot. The real one has not sent a picture yet.

### Video file

Choose **Video file** and pick a clip. It plays in a loop, which makes it the fairest way to compare models.

## 3. Check that it sees the cat

- **Green box:** the cat the robot follows, with how sure the model is and the estimated distance.
- **Yellow box:** another cat.
- **Dashed white box:** what the model found in this one picture.

Play needs the model to be at least 60 % sure.

Distance is a guess until you set it once:

1. Get the whole cat, or a printed cat picture, into view at a distance you have measured.
2. On the **Recognition** tab, type the distance next to **Cat is really at**.
3. Press **Set distance scale**.

Do this again after you switch between **Smallest** and **Sharper** on the iPhone, because the camera may then see a wider or narrower view.

## 4. Play

Press **Play** at the top right. The robot starts when it sees the cat at least 1.5 m away. The line at the top always says what is happening.

| Cat | Robot | State |
|---|---|---|
| farther than 2.5 m and calm | wiggles to invite it | invite |
| coming closer, within 2 m | runs away in a short burst, then waits | retreat, pause |
| within 1.2 m | freezes until the cat is 1.5 m away | freeze |
| within 0.8 m | counts as caught, waits for the cat to step back | caught |
| out of view, or less than 60 % sure | stops, then starts again by itself when it can | fault |

These distances are for the **Mouse** game; other games differ a little. The rings in the top view show them. The camera doesn't move when the virtual robot runs, so the simulator adds the distance it ran. Press **Put the robot back** when it reaches the wall.

## 5. See why it decided that

On the **Live** tab, the row of boxes follows one picture from camera to movement. A red box shows where it got stuck. Below it are the details:

![The winning rule, the safety checks and the last minute](images/sim/decision.jpg)

- **Which rule won:** rules are checked from the top, and the first one that fits is highlighted.
- **Safety gate:** every check must pass, or the robot stops. Turn off **Owner holds play**, **Robot link**, **Battery OK** or **Path clear** to see how it reacts.
- **Last minute:** the cat's distance, the robot's state, loud sounds, and a log.

## 6. Try the robot's poorer camera

An iPhone sees much better than the robot. Tick **Parrot camera** to turn each picture into roughly what the robot would send, and choose **daylight**, **lamp light** or **dim evening**.

![The clean picture next to the Parrot picture, with the score below](images/sim/parrot.jpg)

Your clean picture is on the left. The picture on the right is the one used for play. The score below counts how often the same model finds the cat in each.

Put the phone near the floor, with the lens about 10 cm up, because the robot looks from there. Only the resolution (640 x 480) and 15 pictures a second come from published reviews. The other values are estimates until the robot has recorded a clip.

## 7. Mark what it got wrong

| Press | When |
|---|---|
| **Correct** | the box is on the cat |
| **Missed the cat** | the cat is in the picture but has no box |
| **Not a cat** | the box is on something else |

Each press saves that picture and what the model said to `local\sim\marks` on the laptop. These pictures help to improve recognition later.

## 8. Record

![A recording of the iPhone: the red sign, the versions at the top left and the keep buttons](images/sim/recording.jpg)

**iPhone video is recorded by itself**, from **Start camera** to **Stop camera** on the phone, and is deleted the next day. The red sign on the laptop and the text on the phone say so. To keep it, press:

- **Keep this moment** for the last ten seconds and what follows,
- **Keep all of it** for the whole recording, or
- **Keep** later, in the list or in the player.

**Stop recording** ends the recording and leaves the camera running. It starts again the next time you start the camera on the phone, not after a lost connection. To switch this off, untick **Record the iPhone by itself** on the **Settings** tab.

The laptop's camera and video files are recorded only when you press **Record**.

A recording is cut into parts of 30 seconds, and each part is deleted by itself:

| Part | Lasts |
|---|---|
| iPhone video that was recorded by itself, unusual or not | 1 day |
| ordinary part you recorded with **Record** | 7 days |
| the same, marked by the simulator as unusual: robot caught, cat lost during play, fast approach, two cats, shaky recognition | 30 days |
| kept or marked by you | until you delete it |

Change the days and the most disk space (20 GB) on the **Settings** tab under **How long recordings last**. When the space runs out, the oldest ordinary parts are deleted first.

## 9. Look at a recording

Open the **Recordings** tab.

![The list: best pictures, counts and results of each recording](images/sim/recordings.jpg)

Each recording shows its clearest pictures of the cat and what was found: how often the cat was recognised, how sure the model was, how often it lost the cat, and what the robot did. Click a picture to open the player there, or press **Open**. **All recordings**, the Esc key or the browser's Back button returns to the list. If you look at another tab in between, the recording is still open when you come back.

![The player with two results for the same picture](images/sim/player.jpg)

- **Picture:** the teal box is the result under **Show**, the dashed orange box the one under **Compare with**. A faded box is older: that model did not analyse this picture. The sign at the top left says whether the picture was analysed live or skipped.
- **Table on the right:** what every model said about exactly this picture. Below it is a view from above, with the robot, its distance rings and the cat at that moment, and the log. Click a line of the log to go there.
- **Round signs:** the main events. Point at one to read it, click it to go there. A number means several events close together.
- **Upper strip:** the whole recording. White ticks are pictures analysed live. Bars show how sure the model was: coloured means cat found, grey means not found. The colours at the bottom are the robot's states.
- **Lower strip:** the seconds around the white line, with every single picture. Drag in it for exact positions, and set its length with **Zoom**.

| Key | Moves |
|---|---|
| ← → | one picture |
| Shift + ← → | one second |
| Page Up, Page Down | to the previous or next event |
| A, S | to the previous or next analysed picture |
| W | why did a model miss the cat here? |
| Space | play or pause |
| Home, End | to the start or end |
| Esc | back to the list |

**Replay in the simulator** sends the recording through the simulator again, as if the camera were there, with your current settings. The page changes to **Live** so that you can watch. Press **Back to live** at the top to stop.

## 10. Compare models

![Running another model, and all results side by side](images/sim/compare.jpg)

1. Open a recording and scroll down to **Run recognition again**.
2. Choose a model. Leave **every picture** for a fair comparison, or choose **at live speed** to see how it would have done live, where it skips pictures while it is busy.
3. Press **Run**. The tab shows how far it is, so you can look at something else meanwhile. Afterwards the new result stands next to the live one and is saved with the recording.

The table compares all saved results, and the list below it shows where two of them differ most. Click a time to look at it.

"Never started" means that play did not begin: the model never saw the cat at least 1.5 m away, or, for the live result, play was off. The recorded cat does not react to the robot in a rerun, so trust the recognition rows more than the robot rows. For tests from the command line, see [LIVE-SIM.md](LIVE-SIM.md#as-test-data).

## 11. Why was the cat missed?

![Reasons for one picture, for all three models](images/sim/why.jpg)

**For one picture:** stop at it in the player and press **Why?**, or the W key. After a few seconds you see, for each model:

- where the cat was lost: by the model itself, by tracking, or because play needs 60 %,
- how sure the model was, even far below its limit. The dashed white box is this faint cat,
- what it saw in the cat's place, such as a dog or a chair,
- what happened when it tried again with the picture brighter, sharper, turned, closer, and without the Parrot camera. Underlined means that the cat was found,
- the likely reason.

**For a whole recording:** choose the result under **Show**, scroll down and press **Find reasons**. It counts the reasons for all misses, with times to click, and saves them with the recording. With more than 40 misses it looks at 40, spread over the recording.

The models cannot say why. The reason is worked out from these signs, so take it as a hint, above all for a single picture. A cat that no model noticed is not counted as missed. Nothing leaves the laptop.

## 12. Change when a cat counts

Normally the model and the tracking must be 60 % sure. On the **Recognition** tab, under **When does a cat count?**, you can add rules that change this limit for a single picture.

![The rules, each with its numbers](images/sim/rules.jpg)

| Rule | What it does |
|---|---|
| The cat was here a moment ago | After a clear picture (75 %), 25 % is enough nearby for 1 s. The cat probably turned or jumped. |
| Weak but steady in a dark room | Three pictures in a row at 30 % in the same place count, if the room is dark and the cat was seen clearly in the last 10 minutes. |
| Lost for a blink | When nothing is found right after a clear picture, the cat is taken to be where it was, for 0.4 s. |
| It looks more like something else | A weak cat on a screen, or where the model rather sees a person or an object, does not count. |
| The box covers most of the picture | Weak finds that large do not count. |
| Sure enough on average | Weak pictures at one place count when their average over the last seconds is high enough. No clear picture is needed before. |
| A lower limit for this model | Less than 60 % is enough all the time. |
| Be careful in the dark | In a dark picture more than 60 % is needed. |
| How tracking adds up pictures | Even without rules, two pictures of 45 % in a row are together sure enough. Here you can change that. |
| Ask the next picture | A new find is only likely until the next picture shows a cat nearby too, at least 40 % sure. The robot does not move before that. A picture that is weaker than 40 % waits as well, also when the cat was there a moment ago. |

- **Fixed 60 %** switches all rules off. **Flexible** switches on the rules "The cat was here a moment ago", "Weak but steady", "Lost for a blink", "It looks more like something else" and "The box covers most of the picture". The sets named **confirmed** add "Ask the next picture". The three **Averaged** sets did best on public test videos, each for the model in its name: **sensitive** for the small YOLOX models, **strict** for RT-DETR, **short** for RF-DETR Nano. They still have to prove themselves on your cat. Tick rules and change numbers to make your own.
- **Save as** keeps your settings under a name, also after a restart. With RF-DETR Nano the simulator starts with **Averaged, short**, with every other model with **Fixed 60 %**, and it changes the set when you change the model. A set you chose yourself stays until you restart; then choose it again.
- The line at the top says how the newest picture was judged, and the rule that decided it is highlighted.
- A cat that counts only because of a rule is called **likely**. The robot then stands still, for 5 s at most, and plays on when it is sure again.

- **Why did this picture count?** Open a recording that was judged with rules. Under the picture you see what the model said, what the limit was and which rule changed the result. The list of changes jumps to each such picture.

**On an old recording:** open it, scroll down to **Try other recognition rules**, choose a set and press **Judge again**. It takes a moment, because it uses what the model found before. The new result stands next to the others, with the share of pictures that were sure and likely, and yellow marks in the time line. For a find that had to wait, the player says whether the next picture confirmed it. "Did not confirm" can also mean that the cat hid. Recordings made before 22 December 2026 lack brightness and other things in the picture; for those use **Run recognition again** with the rules chosen there.

## A good ten-minute test

1. Start with `-Phone`, connect the iPhone and set the distance scale.
2. Put the phone near the floor, sideways, and press **Play**. The recording starts by itself.
3. Film the cat for a minute with **Parrot camera** off.
4. Tick **Parrot camera**, choose **lamp light**, and film another minute.
5. Mark every wrong box and every missed cat.
6. Write down the score under the pictures and the "older than 0.25 s" percentage on the **Recognition** tab before you stop the simulator. Both are lost when it stops.

## Settings worth knowing

![The Recognition tab: the camera picture next to the model and the camera's values](images/sim/settings.jpg)

The first five are on the **Recognition** tab, the others on **Settings**.

| Setting | What it does |
|---|---|
| Recognition model | RF-DETR Nano finds the most cats in poor light and is faster than RT-DETR. It is the one chosen at the start. YOLOX Tiny and Nano are faster again but miss far more. |
| The camera is | "The robot's own eyes" cannot tell an absent cat from one beside it. Choose "watching the whole room" only for a camera that sees everything. |
| Oldest usable result | The simulator allows 1 s, the real robot only 0.25 s. The line below it shows how often the real limit was broken. The 100 % in the picture comes from a slow test computer. |
| Camera view across long side | About 65° for the iPhone's normal lens. |
| Cat is really at | Sets the distance scale, see step 3. |
| Game | Mouse is the normal game. Nervous freezes early, Skitter runs in short steps, Sleepy moves little. |
| Room behind the robot | How far it can run before the wall. |
| Start again after a stop | On by default. The real robot waits for you instead. |
| Robot sounds from this laptop | Plays the robot's prey sounds. Off by default. |
| Turn on microphone | Marks loud sounds in the log. The robot does not react to sound. |

Settings go back to the defaults when you restart the simulator, except those for recordings and the language of the hints. Saved rule sets stay, but you choose one again after a restart.

## When something doesn't work

| Problem | Try |
|---|---|
| The iPhone can't open the page | Check that both are on the same Wi-Fi (not a guest network), that the simulator was started with `-Phone`, and that Windows Firewall allows Python on private networks. |
| It worked before, now the iPhone page fails | The simulator was restarted. Scan the new QR code. |
| The phone says the simulator is using another camera | Choose **iPhone in Safari** on the laptop. |
| "This laptop is not on the robot's Wi-Fi" | Join the robot's network in Windows. The simulator tries again by itself. |
| "The robot is connected but sends no pictures" | Close other robot apps, switch the robot off and on, and wait for the next try. |
| "The robot went silent" | Move closer and check its battery. It connects again by itself. |
| Pictures stop | Keep the iPhone page and the simulator tab in front. Browsers slow down hidden pages. |
| "Camera result too old" | Choose a faster model, or close other programs. |
| Distances look wrong | Set the distance scale again, with the whole cat in view. |
| The robot doesn't start | Read the line at the top. Often the cat is closer than 1.5 m or a safety switch is off. |
| "No room to retreat" | Press **Put the robot back**. |

## What happens to the pictures

Pictures stay between the phone and the laptop and are not uploaded anywhere. Live pictures are only kept in memory for a moment. Files are written in two cases, and git ignores both folders:

- **While the simulator records, for iPhone video always:** pictures, results and the log go to `local\sim\recordings`. They expire as described in step 8, or press **Delete** in the list. To record nothing by itself, untick **Record the iPhone by itself** on the **Settings** tab.
- **When you press one of the three mark buttons:** that picture goes to `local\sim\marks`. These do not expire; empty the folder to delete them. With **Parrot camera** on, the clean picture is saved too.

Sound is never recorded.

---

Cat photo: "Chelsea" by Stefan van der Walt, CC0, from [scikit-image](https://github.com/scikit-image/scikit-image).
