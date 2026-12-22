# Recognition rules

When is a weak picture still the cat? The detector gives a confidence for each picture, and the play logic needs 60 %. A rule moves that limit for one picture, because of what came before or what else is in it, or lets a new find wait for the next picture. Rules are small parts that can be switched, tuned, saved, tried on old recordings, and used unchanged by the robot.

```
detector (boxes from 20 %) -> TrackingEstimator -> RuledEstimator (rules) -> CatObservation -> PlaySession, PlayGate
```

The simulator, its reruns, `video.py analyze --rules` and `vision.VideoPerception(detector, RuledEstimator(...))` all run the same class. No live robot code path uses the front camera for play yet; when one does, it passes the same estimator and the same saved file.

## What rules may do

- **Without rules nothing changes.** The preset "Fixed 60 %" is the default, and a test compares its output with the plain tracker.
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

All numbers are first guesses, not tuned on Tiri.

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
