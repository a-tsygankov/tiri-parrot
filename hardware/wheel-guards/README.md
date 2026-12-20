# Bite guards for the Jumping Sumo wheels

Printable guards that keep Tiri's mouth and paws off the wheels. The model is parametric ([`wheel_guards.py`](wheel_guards.py), CadQuery). Ready-to-slice 3MF files are in [`print/`](print/).

![Fit preview](print/preview_fit.png)

## Parts

| File | Print | Material | What it does |
| --- | --- | --- | --- |
| `fender_right.3mf`, `fender_left.3mf` | 1 each | PETG | Fixed shroud over the tread from 15° below the front to 15° below the rear, plus a solid side plate over the open wheel and its spokes |
| `bridge.3mf` | 1 | PETG | Joins both fenders over the body; its foot sits on the body top on VHB tape |
| `tire_boot.3mf` | 2 (optional) | TPU 95A | Sleeve over the foam tread, so the part that touches the floor survives bites |

How it holds on: the guard set never touches the wheels. The bridge's foot is taped to the top of the body, the two fenders bolt to the bridge, and each fender hangs over its wheel with a 3 mm gap all round. The tire boots are separate and simply stretch over the tread. See [Mounting](#mounting).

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
| Bridge | PETG | 3.5 mm (`tab_t`) | Plate down, foot up, no supports |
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

### Hardware

| Item | Qty | Notes |
| --- | --- | --- |
| M3 × 10 button-head screw (ISO 7380), stainless | 4 | Smooth domed head on top, nothing for a tooth to catch |
| M3 nylon-insert lock nut | 4 | Does not loosen from vibration |
| M3 washer | 4 (optional) | Under the nuts if the slots are worn |
| 3M VHB foam tape, 1.1 mm (5952) or 2.3 mm (4991) | about 20 × 25 mm | Holds the bridge foot to the body; stack layers to fill a small gap |
| Isopropyl alcohol and a cloth | | Cleans the body top so the tape sticks |
| 3 mm hex key | | Doubles as a 3 mm feeler gauge for the gaps |

### Steps

1. **Choose the wheel position first.** The model assumes the wheels are **extended** (188 mm across). If you use them retracted, rebuild with `--set track_outer=143` before printing. Don't change the wheel position with the guards on.
2. **Fit the tire boots (optional).** Hook one boot lip over the tread edge, then work the boot around the wheel like a bicycle tyre until both lips sit over the tread edges. Spin the wheel and check the boot doesn't creep.
3. **Pre-assemble the frame.** Lay the bridge with its foot pointing down. Put each fender's strap on top of the bridge so the strap holes line up with the bridge slots. Push the 4 screws down through the straps and the slots, and thread the nuts on underneath, finger-tight.
4. **Dry fit.** Lower the frame onto the robot so the foot rests on the body top, between the wheels, and each fender sits over its wheel. Slide each fender in its slots until there is a 3 mm gap between its side plate and the wheel's outer face (the hex key should just pass). Check the gap above the tread too.
5. **Check the foot height.** The foot should touch the body top with the fenders level and the 3 mm gaps even. If it hovers, stack tape to fill up to about 3 mm; if more, measure the height of the body top above the axle and rebuild with `--set body_top_z=<value>`. If the foot lifts the fenders, the foot is too tall: lower `body_top_z` the same way.
6. **Tighten.** Tighten the 4 screws so the fenders can't slide. Don't crush the PETG.
7. **Tape it.** Lift the frame off, clean the body top with isopropyl alcohol, stick the VHB to the bottom of the foot, then press the frame onto the body for 30 seconds. VHB reaches most of its strength after about 24 hours: wait a day before play.
8. **Final check.** Spin each wheel by hand: no rubbing, no clicks. Press down on each fender: it flexes back and never touches the wheel.

**Mind the battery cover.** If the body top you tape to is the battery hatch, the whole guard set comes off with the hatch when you change the battery. Either tape to a fixed part of the body or accept removing the guards with the hatch.

**Removing.** Undo the 4 screws to take the fenders off. To free the foot, saw through the tape with dental floss or fishing line and roll the remaining adhesive off with a thumb. Don't pry with a blade.

**Weak point.** The single taped foot carries both fenders. A cat leaning on one fender twists the foot. If the tape lets go in the bench test, tell me: the next version can add a strap or a second mounting point once we know where the body has a solid spot.

## Cat-safety checks

The model enforces 3 mm between every fixed part and the booted wheel (no claw or tooth enters a gap under 4 mm), keeps the side plate 10 mm above the floor, and rounds every outside edge. After printing, still:

- Spin each wheel by hand: nothing rubs, and nothing clicks against the red hub. If the hub sticks out past the tread, raise `clear` (up to 3.5 mm).
- Check that no screw tip or nut sticks out where a paw can reach.
- Inspect for cracks after every session, and retire a cracked part.
- Keep the jump spring disabled. The guards change how the robot lands.

## Printing

- Fenders print standing on the side plate, 127 × 114 × 98 mm. Bridge 22 × 88 × 24 mm. Boot 117 × 117 × 29 mm.
- 3MF is the default format. STL and STEP are written next to it on each build but not committed; `assembly_robot_coords.step` has all parts in place for a CAD fit check.

![Print orientation](print/preview_print.png)
