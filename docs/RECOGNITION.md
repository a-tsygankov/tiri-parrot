# Recognition rules

When is a weak picture still the cat? The detector gives a confidence for each picture, and the play logic needs 60 %. A rule moves that limit for one picture, because of what came before or what else is in it, or lets a new find wait for the next picture. Rules are small parts that can be switched, tuned, saved, tried on old recordings, and used unchanged by the robot.

```
detector (boxes from 20 %) -> TrackingEstimator -> RuledEstimator (rules) -> CatObservation -> PlaySession, PlayGate
```

The simulator, its reruns, `video.py analyze --rules` and `vision.VideoPerception(detector, RuledEstimator(...))` all run the same class. No live robot code path uses the front camera for play yet; when one does, it passes the same estimator and the same saved file.

## What rules may do

- **Without rules nothing changes.** The preset "Fixed 60 %" is the default everywhere except in the live simulator with RF-DETR Nano, and a test compares its output with the plain tracker.
- **A cat that counts only because of a rule is `likely`, never `present`.** The robot stands still, 5 s at most, see [PLAY.md](PLAY.md#a-likely-cat). A wrong guess costs a pause, not a movement.
- **The strictest rule wins.** A careful rule (`other_thing`, `whole_picture`, `poor_light`) says what is needed at least, whatever the lowering ones allow. That can also be less than 60 %.
- **Weak pictures are no evidence for each other.** Only pictures that were clear by themselves are remembered as "the cat was here".
- **A picture that could not be judged stays unknown.**
- Safety limits (distance, speed, freshness, stops) are not rules and cannot be plugged.

## The rules

| Id | Effect | Numbers (default) |
|---|---|---|
| `just_seen` | lowers after a clear picture, nearby | `seconds` 1.0, `before` 0.75, `confidence` 0.25, `reach` 0.3 |
| `weak_streak` | lowers for steady weak finds in the dark, if the cat was seen clearly before | `pictures` 3, `confidence` 0.3, `light` 0.35, `minutes` 10 |
| `on_average` | lowers when the average of the last moments at one place is high enough; pictures without a find count as 0, another thing there can count against it | `seconds` 1.0, `average` 0.4, `pictures` 3, `against` 0 |
| `lower_limit` | lowers always, for a model that is rarely very sure | `confidence` 0.5 |
| `short_gap` | takes the cat to be where it was when nothing is found | `seconds` 0.4 |
| `other_thing` | raises on a screen (television, laptop, phone) and where another class is more likely | `confidence` 0.6, `share` 1.0 |
| `whole_picture` | raises for boxes that cover much of the picture | `share` 0.5, `confidence` 0.6 |
| `poor_light` | raises in the dark, also for a sure cat | `light` 0.2, `confidence` 0.7 |
| `tracking` | other numbers for how tracking adds up finds of one cat | `start` 0.4, `keep` 0.2, `carry` 0.7, `hold` 0.4 s, `fade` 0.2 s |
| `next_picture` | a new cat, or a weak picture of a known one, is only likely until the next picture shows it | `pictures` 1, `confidence` 0.4 |

`light` is the mean brightness of the picture, 0 to 1. A phone brightens dark rooms by itself, so it is only a rough sign.

The default numbers are first guesses. The two **Averaged** sets were searched for on public footage (see "Which set for which model"). Nothing is tuned on Tiri.

### Tracking is a dynamic threshold too

Even without rules the limit is not simply 60 % for each picture. `TrackingEstimator` adds up finds of the same cat: two pictures of 45 % in a row at one place are 62 % together, so the cat is sure. `tracking` changes those numbers. The unchanged tracker runs beside it, and a cat that is sure only with the changed numbers counts as likely.

### Asking the next picture

`next_picture` is for wrong "sure" finds. The robot stands still on the first picture and may move from the second one. Without a cat in the second picture the find is dropped. A confirmed cat stays confirmed while the tracker follows it, but a picture in which the model itself is weak waits as well: tracking can lift a 35 % find on a table over 60 % right after the cat was seen.

- **Not confirmed does not mean wrong.** A cat can hide behind a table right after one good picture. The rule therefore only holds back movement; it does not remember the place as false.
- **A false find that stays where it is passes**, for example a table that looks like a cat in two pictures.
- **The robot cannot see ahead, a recording can.** The player says for each waiting find whether later pictures confirmed it, and the comparison counts them. The status of the picture stays what the robot would have known.
- It is in the sets "Fixed 60 %, confirmed" and "Flexible, confirmed". "Fixed 60 %" and "Flexible" are as before, so older results stay comparable.

## What was measured (2026-12-22)

RT-DETR on public clips that stay out of the repository, as filmed and through the Parrot camera's "dim evening". Share of pictures:

| Footage | Pictures | Sure, both sets | Likely with "Flexible" |
|---|---|---|---|
| 14 cat clips, as filmed | 672 | 78 % | 3 % |
| the same, dim evening | 653 | 59 % | 3 % |
| zoo film, as filmed | 471 | 6 %, mostly tigers | 1 % |
| the same, dim evening | 426 | 32 %, tigers and false cats | 2 % |

- The zoo film is a worst case: a clear cat was put 1 s before every 5 s of film, so that the rules expect one.
- Without the two raising rules, 73 instead of 10 of the dim zoo pictures were likely. The raising rules matter as much as the lowering ones.
- In the dim zoo film the model itself is often sure of a cat that is not there. Raising both limits to 0.8 cut that from 32 % to 11 %, but sure pictures of real cats in dim light fell from 59 % to 19 %. The default stays at 0.6.
- On an iPhone recording with a cat, pictures at 26 to 33 % right after one at 79 % became likely with "Flexible". A face on a television at 41 % did not. That recording has no brightness and only the best box's confidence, so it does not test every rule.
- The gain on these short clips is small. Whether it helps in Tiri's room can only be seen on recordings from there.

With `next_picture` on top of the fixed limit, share of pictures (44 cat clips, zoo film without its tigers; every picture judged):

| Footage | Pictures | Sure, fixed 60 % | Sure, confirmed | Waiting, confirmed later | Waiting, not confirmed |
|---|---|---|---|---|---|
| cats, as filmed | 2112 | 76 % | 70 % | 4 % | 2 % |
| cats, dim evening | 1960 | 49 % | 44 % | 3 % | 2 % |
| zoo film, as filmed | 366 | 0.8 % | 0.3 % | 0.3 % | 0.3 % |
| zoo film, dim evening | 324 | 24 % | 16 % | 5 % | 3 % |

A few waiting pictures at the end of a clip have no answer. Asking for 50 % instead of 40 % cuts the dim zoo film to 6 %, but the dim cats to 32 %.

## Tracing: what did a rule change, and why?

While rules are on, every analysed picture stores in its `verdict`:

| Field | Meaning |
|---|---|
| `before`, `after` | the status without any rule, and with them: `present` (sure), `likely`, `unknown` |
| `accepted`, `blocked`, `waits` | the rule that decided, and in which direction |
| `limit`, `confidence` | how sure the model had to be, and how sure it was |
| `votes` | every rule that had a say: its name, the confidence it was asked about, the limit it wanted (or `wait`) |
| `facts` | what the rules knew: `light`, seconds since the last clear picture (`since_clear`) and how sure that was (`clear`) |

The boxes, other things and brightness are stored beside it, and each result names the software that made it (`made_with`) and its settings. The player shows the trace under the picture and lists all places where rules changed something. As a table:

```sh
python -m tiri_parrot.sim_replay trace <recording> --run <result> > trace.csv
```

## Rule lab

`scripts/rule_lab.py` tries rules on what models found in labelled films. The models run once; after that a set of rules takes about a second, so thousands can be compared.

- `search` tries random sets and then neighbours of the best ones, on the films of the split `tune`. Every try is written to `<model>-search.jsonl` with its settings and scores.
- `pick` takes the best set for each budget of false pictures, leaves out what does not help, and judges it on the films of the split `hold`, which the search never saw.
- `score` and `trace` do the same for a built-in or saved set.

Input: `<model>-<look>.jsonl` with one film a line (`film`, `kind`, `split`, `w`, `h`, `rows` of time, number, light, cats, other things), and `truth.json` with the cat boxes per film and time: those that must be found and those that may be.

Points: a sure cat 1, a likely one 0.6, a wrong sure picture -2, a wrong likely one -0.6. Each kind of film and each light weighs the same.

## Which set for which model (2026-12-22)

About 700 to 900 combinations of rules and numbers per model were tried with `scripts/rule_lab.py` on one half of the footage and judged on the other half. The default is still "Fixed 60 %".

| Model | Recommended set | Why |
|---|---|---|
| YOLOX-Nano, YOLOX-Tiny | "Averaged, sensitive (YOLOX)" | They miss cats more than they invent them, so weak finds that repeat are worth counting. |
| RF-DETR Nano | "Averaged, short (RF-DETR Nano)" | See [below](#rf-detr-nano-2026-12-23). |
| RT-DETR | "Averaged, strict (RT-DETR)" | It gives dogs 20 % and more as a cat all the time. The sensitive set counted a cat in 29 % of the pictures without one. |

Both sets average the last 2.4 s at one place and need 20 % there. Both let a track start only from a find of 60 %, instead of adding up weaker ones; that removes the wrong sure pictures that tracking had lifted. "Strict" needs 3 pictures instead of 2 and subtracts 80 % of what another class scores at the same place.

Results on the half kept aside, ranked by points. Shares of pictures; "right" are pictures of a cat that counted at the right place, "wrong" are pictures without a cat that counted.

| Model | Rank | Set | Right: sure + likely | Wrong: sure + likely | Lost, per 100 | First sure picture after | Points |
|---|---|---|---|---|---|---|---|
| YOLOX-Nano | 1 | Averaged, sensitive | 35 + 13 % | 1.8 + 4.3 % | 2.7 | 3.4 s | 0.362 |
| | 2 | Averaged, strict | 35 + 10 % | 1.8 + 2.2 % | 2.6 | 3.4 s | 0.359 |
| | 3 | Flexible | 39 + 2 % | 3.1 + 1.3 % | 3.0 | 3.0 s | 0.338 |
| | 4 | Fixed 60 % | 39 + 0 % | 3.1 + 0 % | 3.9 | 3.0 s | 0.332 |
| | 5 | Flexible, confirmed | 33 + 8 % | 2.1 + 2.0 % | 3.1 | 3.2 s | 0.327 |
| | 6 | Fixed 60 %, confirmed | 33 + 6 % | 2.1 + 1.0 % | 3.9 | 3.2 s | 0.320 |
| YOLOX-Tiny | 1 | Averaged, sensitive | 43 + 9 % | 2.4 + 2.7 % | 3.4 | 2.9 s | 0.420 |
| | 2 | Averaged, strict | 43 + 7 % | 2.4 + 1.4 % | 2.9 | 2.9 s | 0.411 |
| | 3 | Flexible | 46 + 4 % | 3.2 + 2.2 % | 2.6 | 2.5 s | 0.402 |
| | 4 | Fixed 60 % | 46 + 0 % | 3.2 + 0 % | 4.2 | 2.5 s | 0.394 |
| | 5 | Flexible, confirmed | 39 + 10 % | 2.5 + 2.8 % | 2.8 | 2.9 s | 0.382 |
| | 6 | Fixed 60 %, confirmed | 39 + 7 % | 2.5 + 0.7 % | 4.2 | 2.9 s | 0.378 |
| RT-DETR | 1 | Averaged, sensitive | 63 + 31 % | 5.1 + **23.6 %** | 1.7 | 1.2 s | 0.562 |
| | **2** | Averaged, strict | 63 + 5 % | 5.1 + 1.6 % | 2.7 | 1.2 s | 0.542 |
| | 3 | Fixed 60 %, confirmed | 61 + 5 % | 5.6 + 2.0 % | 5.4 | 0.9 s | 0.512 |
| | 4 | Flexible, confirmed | 61 + 9 % | 5.6 + 6.9 % | 3.7 | 0.9 s | 0.506 |
| | 5 | Fixed 60 % | 66 + 0 % | 7.6 + 0 % | 5.4 | 0.7 s | 0.495 |
| | 6 | Flexible | 66 + 5 % | 7.5 + 5.1 % | 3.6 | 0.7 s | 0.494 |

- **The recommended sets trade a few sure pictures for fewer wrong ones.** Change of points against "Fixed 60 %", with the range that covers 95 % of 600 resamplings of the films: Nano +0.031 (0.011 to 0.051), Tiny +0.027 (0.011 to 0.044), RT-DETR strict +0.047 (0.011 to 0.083). Wrong sure pictures fall by about 40 %, 25 % and 33 %.
- **The cost is time.** The first sure picture comes 0.4 to 0.5 s later on average.
- **"Sensitive" wins on points with RT-DETR and is still not recommended.** A wrong likely picture costs little in points, but here there are too many of them.
- **RT-DETR is the model where rules are easiest to get wrong.** The best sets of its search scored 0.393 instead of 0.071 on the first half, where a few dogs decide, and 0.453 instead of 0.495 on the second. They were dropped. The strict set comes from the small models and was fixed before RT-DETR was judged in clean and dim light.
- **With every second picture** (a slower computer) the order stays the same for the recommended sets, with smaller gains for RT-DETR (+0.012, not clearly more than chance).
- **Rules do not cure darkness.** In "dim evening" the share of sure pictures stays at 4 % (Nano), 11 % (Tiny) and 38 % (RT-DETR). The model matters more than the rules.

What the numbers rest on: 62 cat clips, 40 pictures with and 44 without a cat (22 of them dogs or toys) filmed by a virtual moving camera, 44 videos without a cat, each as filmed, in "lamp light" and in "dim evening", at 8 pictures a second. RT-DETR ran on 115 to 123 of the 198 films, chosen by kind, so its numbers must not be compared with the YOLOX ones. In the clips a much stronger model (D-FINE-L) said where the cat is, checked by eye on samples; pictures where it saw nothing were left out. The kept-aside half was looked at several times while choosing between sets, so the gains are probably a little smaller in truth. The points are a choice, not a measurement. None of it is Tiri.

## RF-DETR Nano (2026-12-23)

Added as `rfdetr-nano`. Since package 0.19.0 the live simulator starts with it and with its set "Averaged, short (RF-DETR Nano)", on the owner's decision. A set the user chose stays when the model changes; otherwise each model brings its own. Replays use the recorded rules, the command line tools and the robot code are unchanged.

**Alone, on 750 pictures** (460 with a cat). Share of cats found when the limit is set so that 5 % of the pictures without a cat count, and at 60 %:

| Model | Limit for 5 % | Photos | Photos, dim | Clips | Clips, dim | Real dark photos | At 60 %, same order | Dogs at 60 % |
|---|---|---|---|---|---|---|---|---|
| RF-DETR Nano | 26 % | 97 | 79 | 90 | 82 | 81 | 92, 55, 71, 54, 69 | 3 % |
| RT-DETR | 49 % | 93 | 41 | 76 | 33 | 71 | 92, 33, 62, 25, 63 | 4 % |
| YOLOX-Tiny | 42 % | 84 | 24 | 51 | 11 | 49 | 78, 14, 41, 6, 42 | 3 % |
| RF-DETR Nano, shape kept with borders | 23 % | 93 | 78 | 87 | 68 | 81 | not taken | |
| ESPDet-Pico Cat 416 | 90 % | 55 | 23 | 59 | 18 | 36 | 91, 52, 88, 46, 68 | **49 %** |
| ESPDet-Pico Cat 224 | 84 % | 49 | 21 | 48 | 19 | 32 | 76, 45, 83, 47, 53 | **41 %** |

- **Keeping the picture's shape does not help.** The model was made for stretched pictures. A 4:3 input does not work with this export.
- **ESPDet-Pico Cat** (0.36 million parameters, made for the ESP32) finds cats well for its size but knows only cats, so it takes nearly half of the dogs for one. Not added. Its code and `.pt` weights are AGPL-3.0; Espressif's ready INT8 files in esp-dl come under MIT. Tested from the `.pt` files, not in INT8 on a chip.

**In films, with rules.** 142 films of up to 20 pictures: 62 cat clips, 32 pans over photos with a cat, 24 with a dog, 24 with neither, each clean, in "lamp light" and in "dim evening". On the half kept aside:

| Set | Right: sure + likely | Wrong: sure + likely | Lost, per 100 | Points |
|---|---|---|---|---|
| **Averaged, short (RF-DETR Nano)** | 85 + 5 % | 0.5 + 1.5 % | 3.2 | 0.856 |
| Averaged, sensitive | 84 + 6 % | 1.8 + 1.6 % | 3.0 | 0.826 |
| Averaged, strict | 84 + 4 % | 1.8 + 1.3 % | 2.6 | 0.817 |
| Fixed 60 % | 85 + 0 % | 1.8 + 0 % | 4.1 | 0.816 |

- **Its own limit is 20 % on average over one second, in at least two pictures, for a likely cat.** For a sure cat 60 % stays: moving it down to 40 % found 4 points more cats and doubled the wrong sure pictures.
- The set's gain over "Fixed 60 %" is 0.040 points (0.017 to 0.064 in 95 % of 300 resamplings), and 0.061 with every second picture only.
- **Against RT-DETR on the same 48 films, both at "Fixed 60 %":** 88 against 76 % sure and right, 2.7 against 6.6 % sure and wrong.
- **On the owner's 4 recordings** (417 pictures of one evening, cat visible in 131, judged by eye on the laptop; 10 more were unclear):

| Model and rules | Right: sure + likely | Wrong: sure + likely | Missed | Times lost | Time |
|---|---|---|---|---|---|
| RF-DETR Nano, Averaged short | 95 + 6 | 0 + 0 | 30 | 4 | 75 ms |
| RF-DETR Nano, Fixed 60 % | 96 + 0 | 0 + 0 | 35 | 7 | 75 ms |
| RT-DETR, Fixed 60 % | 79 + 0 | 3 + 0 | 52 | 13 | 143 ms |
| RT-DETR, Averaged strict | 71 + 6 | 2 + 2 | 54 | 9 | 143 ms |
| RT-DETR, Averaged sensitive | 71 + 17 | 2 + 13 | 43 | 13 | 143 ms |

- Limits of the films: the wrong pictures rest on 48 films without a cat, mostly on a few dogs. The rules were chosen after about 400 tries on the other half. These films are not those of the table above, so do not compare the points. Only the 4 recordings show Tiri.

## Pictures judged by a person

`scripts/hard_pictures.py` makes the data for a review page: the pictures on which the models did worst, and for each model and rule set its confidence, the limit at that moment, the rule behind it and the decision. A person says whether there is a cat and where. The page, its stored answers and the pictures are kept outside the repository.

- **First batch, `hard-1` (2026-12-22): 45 pictures**, 27 with a cat by the collection's labels and 18 without. They come from 303 openly licensed photos of COCO val2017, which the models were not trained on. A virtual camera pans over each for 2.5 s, 8 pictures a second, as filmed, in "lamp light" or in "dim evening". The picture to judge is the one from 1.5 s on that most settings got wrong.
- **They are chosen because models fail, so shares on them say nothing about normal pictures.** Use them to compare settings, and check a change with the rule lab as well.
- **Another model:** `find FOLDER --model NAME`, or write `finds/NAME.json` in the same form, then `build FOLDER`. The pictures stay the same, so earlier answers still count.
- **RF-DETR Nano and Small were added on 2026-12-23.** They had no part in choosing the pictures, so the pictures favour them. `models.json` holds each model's own limit: the confidence with 5 % false alarms on 290 pictures without a cat from a separate test (YOLOX-Nano 37 %, YOLOX-Tiny 42 %, RT-DETR 49 %, RF-DETR Nano 26 %, RF-DETR Small 22 %).
- Finds below 20 % are shown, but the rules never get them, as on the robot.

**What Andrey saw (2026-12-23):** a cat in 22 pictures, none in 19, not sure in 4. He gave every answer before seeing the results. The "own limit" columns look at the picture alone; "fixed 60 %" includes tracking.

| Model | Own limit | Found of 22, false of 19 | Fixed 60 %: found, false |
|---|---|---|---|
| YOLOX-Nano | 37 % | 0, 7 | 0, 7 |
| YOLOX-Tiny | 42 % | 1, 10 | 1, 10 |
| RT-DETR | 49 % | 8, 11 | 10, 14 |
| RF-DETR Nano | 26 % | 20, 3 | 20, 2 |
| RF-DETR Small | 22 % | 20, 3 | 16, 3 |

- **The model matters far more than the rules.** With RF-DETR Nano all six sets find 20 cats, two find one more place that is wrong, and false alarms stay at 2 or 3. That is too little to rank the sets.
- **With RT-DETR** "Averaged, strict" has the fewest false alarms (11 instead of 14) and finds 9 instead of 10. "Averaged, sensitive" finds 18, with 16 false alarms.
- **Answers and labels differ in 3 pictures**: 318238 (two dogs, labelled as a cat), 494634 (a blurred dark animal close to the camera) and 14831 (only fur). The last two are the false alarms of RF-DETR Nano at 60 %.
- The lead of RF-DETR is partly the choice of pictures. None of this is Tiri, and no default was changed.

## Saved sets

`{"kind": "tiri-recognition-settings", "schema": 1, "name": ..., "settings": {"rule_just_seen": true, "rule_just_seen_seconds": 1.0, ...}}`, one file per set in `local/sim/settings/recognition`. The simulator page saves, loads and deletes them. On the command line:

```sh
python -m tiri_parrot.sim_replay rules <recording> Flexible            # or a saved name, or a file; judges stored finds again
python -m tiri_parrot.video analyze <clip> --detector rtdetr --rules <file> --summary
python scripts/eval_real_clips.py <folder> --detector rtdetr --rules Flexible
```

## Adding a rule

In `tiri_parrot/recognition.py`:

```python
@REGISTRY.add
@dataclass(frozen=True)
class NearTheBowl(Rule):
    id = "near_bowl"
    title = "At the food bowl"
    detail = "The cat is often here, so less is enough."
    confidence: float = number(0.4, 0.2, 0.6, "Now enough")

    def limit(self, look):  # or confirmed(look), to let a new find wait; look has the box, confidence, scene, the last clear sighting and the last 5 s
        return self.confidence if look.box is not None and near(look.box, BOWL, 0.2) else None
```

Settings, their check, saving, the controls on the page, reruns and the command line follow from this. The built-in sets name their rules, so a new one is off everywhere until a set uses it. Add a test to `tests/test_recognition.py`.

## Adding another kind of logic

`plugins.py` knows nothing about cats. A game part needs a `Registry("game", "game")` and its own base class with the question it answers; `Profiles` then saves its settings next to the recognition ones. Its result must still pass `PlayGate`. Not built yet.

## Ideas not built

Hearing a meow as extra evidence, places that often give false finds, telling Tiri from other cats.
