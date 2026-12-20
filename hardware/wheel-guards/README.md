# Bite guards for the Jumping Sumo wheels

Printable guards that keep Tiri's mouth and paws off the wheels. The model is parametric ([`wheel_guards.py`](wheel_guards.py), CadQuery). Ready-to-slice 3MF files are in [`print/`](print/).

![Fit preview](print/preview_fit.png)

## Parts

| File | Print | Material | What it does |
| --- | --- | --- | --- |
| `fender_right.3mf`, `fender_left.3mf` | 1 each | PETG | Fixed shroud over the tread from 15° below the front to 15° below the rear, plus a solid side plate over the open wheel and its spokes |
| `bridge.3mf` | 1 | PETG | Joins both fenders over the body with tool-free latches; its foot sits on the body top on VHB tape |
| `tire_boot.3mf` | 2 (optional) | TPU 95A | Sleeve over the foam tread, so the part that touches the floor survives bites |

How it holds on: the guard set never touches the wheels. The bridge's foot is taped to the top of the body, each fender's strap slides into the bridge rails and clicks onto a latch, and each fender hangs over its wheel with a 3 mm gap all round. The tire boots are separate and simply stretch over the tread. See [Mounting](#mounting).

A screw version (4 × M3, ±5 mm width adjustment) is in [`print/screw/`](print/screw/): build it with `--set joint=screw`.

![Latch close-up](print/preview_latch.png)

## Sizes used

From Andrey's tape-measure photos on 2026-12-20, so expect ±2 to 3 mm:

| Parameter | Value | Source |
| --- | --- | --- |
| `wheel_d` tread diameter | 115 mm | ~4.5 in on the tape (Parrot lists robot height 110 mm) |
| `wheel_w` tread width | 26 mm | ~1 in on the tape |
| `track_outer` outer face to outer face | 188 mm | ~7.4 in, wheels **extended** as photographed (Parrot: 185 mm extended, 143 mm retracted) |
| `body_top_z` body top above the axle | 38 mm | **Estimate.** Sets the bridge foot height |

Before printing everything, measure `wheel_d` with calipers and the body-top height above the axle, then rebuild:

```bash
pip install cadquery
python hardware/wheel-guards/wheel_guards.py --set wheel_d=114 --set body_top_z=35
python hardware/wheel-guards/wheel_guards.py --set track_outer=143     # wheels retracted
```

The build prints a fit report ([`print/report.txt`](print/report.txt)) and refuses a `clear` of 4 mm or more.

## Material and thickness

| Part | Material | Thickness | Slicer |
| --- | --- | --- | --- |
| Fender shroud | PETG | 2.0 mm (`wall`) | 0.4 mm nozzle, 0.2 mm layers, 5 perimeters so the wall is solid, 235 to 245 °C, no supports, 5 mm brim (the strap is a tall fin) |
| Fender side plate | PETG | 1.6 mm (`lip_t`) | Printed flat on the bed; 4 perimeters plus solid top/bottom |
| Bridge | PETG | 3.5 mm plate (`tab_t`), 2.0 mm latch tongues (`snap_t`) | Foot on the bed, supports under the plate only; 100 % infill |
| Tire boot | TPU 95A | 1.6 mm (`boot_t`); 1.2 mm saves 10 g | 20 to 25 mm/s, 4 perimeters, 100 % infill, no supports |

- **PETG** bends before it breaks, so a bite dents it instead of snapping off a shard. If tooth marks go deep, raise `wall` to 2.4 mm.
- **Do not use PLA** (brittle, sharp splinters) or **carbon- or glass-filled** filament (fibres and sharp fracture edges).
- **TPU 95A** resists tearing far better than the stock foam. 85A grips better but tears sooner and is harder to print.
- Prefer natural or plain-coloured filament without glitter or metal fill. These parts are guards, not chew toys.

## Weight

The fenders and bridge weigh about 114 g, and the two boots add about 50 g (40 g at 1.2 mm). The robot weighs 180 g, so the full set nearly doubles its mass. Before any session with Tiri:

1. Fit the fenders and bridge only, and bench-check acceleration, stop distance and battery drain against the earlier bench numbers.
2. Add the boots only if Tiri still bites the bottom of the tread.
3. If the motors struggle, drop the boots first, then try `lip_t=1.2`.

## Mounting

### How the latch works

The bridge has two rails with 45° undercuts and a stop block in the middle. Each fender strap has matching 45° edges and a window. You slide the strap in from the outside along the rails. Its leading edge rides over the ramp of a springy tongue in the bridge and pushes it down. When the strap reaches the stop, the tongue's barb clicks up into the window.

- **Can't slide out:** the barb's square back face catches the window edge.
- **Can't lift off:** the rail undercuts hold the strap's edges.
- **Can't slide further in:** the centre stop.
- **Click-in force** is about 11 N (a firm push). The tongue bends 1.2 mm with 1.6 % strain at its root, well under what PETG tolerates, so it survives many cycles.
- **To release:** push the barb down through the strap window with a small flat screwdriver and slide the fender out. A paw can't do that: the barb sits below the strap surface.

### Hardware

| Item | Qty | Notes |
| --- | --- | --- |
| 3M VHB foam tape, 1.1 mm (5952) or 2.3 mm (4991) | about 30 × 10 mm | Holds the bridge foot to the body; stack layers to fill a small gap |
| Isopropyl alcohol and a cloth | | Cleans the body top so the tape sticks |
| Small flat screwdriver | | Releases the latches |
| 3 mm hex key or drill bit | | A 3 mm feeler gauge for the gaps |

The screw version instead needs 4 × M3 × 10 button-head screws and 4 × M3 nylon-insert nuts.

### Steps

1. **Choose the wheel position first.** The model assumes the wheels are **extended** (188 mm across). If you use them retracted, rebuild with `--set track_outer=143` before printing. Don't change the wheel position with the guards on.
2. **Test the latch off the robot.** Slide one fender strap into the bridge until it clicks, check it won't pull out, then release it with the screwdriver. If it is too stiff, rebuild with `--set barb_h=1.0`; too loose, `--set fit_c=0.2`.
3. **Fit the tire boots (optional).** Hook one boot lip over the tread edge, then work the boot around the wheel like a bicycle tyre until both lips sit over the tread edges. Spin the wheel and check the boot doesn't creep.
4. **Dry fit the bridge.** Set the bridge on the body top, between the wheels, rails running left to right. Slide both fenders in until they click. Check there is a 3 mm gap between each side plate and its wheel (the hex key should just pass) and above each tread.
5. **Check the foot height.** The foot should touch the body top with the fenders level and the gaps even. If it hovers, stack tape to fill up to about 3 mm. If the gap is bigger, or the foot pushes the fenders up, measure the height of the body top above the axle and rebuild with `--set body_top_z=<value>`.
6. **Tape it.** Release and remove the fenders. Clean the body top with isopropyl alcohol, stick the VHB to the bottom of the foot, and press the bridge onto the body for 30 seconds. VHB reaches most of its strength after about 24 hours, so wait a day.
7. **Click the fenders in.** Then spin each wheel by hand: no rubbing, no clicks. Press down on each fender: it flexes back and never touches the wheel.

**Mind the battery cover.** If the body top you tape to is the battery hatch, the bridge comes off with the hatch when you change the battery. Either tape to a fixed part of the body or accept removing the guards with the hatch. A clip-on bridge that needs no tape is planned once the body is measured.

**Removing.** Release the latches and slide the fenders out. To free the foot, saw through the tape with dental floss or fishing line and roll the remaining adhesive off with a thumb. Don't pry with a blade.

**Weak point.** The single taped foot carries both fenders. A cat leaning on one fender twists the foot. If the tape lets go in the bench test, the clip-on bridge replaces it.

## Cat-safety checks

The model enforces 3 mm between every fixed part and the booted wheel (no claw or tooth enters a gap under 4 mm), keeps the side plate 10 mm above the floor, and rounds every outside edge. After printing, still:

- Spin each wheel by hand: nothing rubs, and nothing clicks against the red hub. If the hub sticks out past the tread, raise `clear` (up to 3.5 mm).
- Check that no screw tip or nut sticks out where a paw can reach.
- Inspect for cracks after every session, and retire a cracked part.
- Keep the jump spring disabled. The guards change how the robot lands.

## Printing

- Fenders print standing on the side plate, 127 × 114 × 96 mm, no supports.
- The latch bridge (30 × 52 × 29 mm) prints the way it's used, foot on the bed, with supports **only under the plate** (tree supports, 0.2 mm Z gap). Clear any support from under the two tongues so they can flex.
- Boot 117 × 117 × 29 mm.
- 3MF is the default format. STL and STEP are written next to it on each build but not committed; `assembly_robot_coords.step` has all parts in place for a CAD fit check.

![Print orientation](print/preview_print.png)
