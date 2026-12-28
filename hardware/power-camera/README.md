# Big battery and ESP32 camera for the Jumping Sumo

Printable parts that put one protected 18650 cell in place of the Parrot pack and hold a Seeed XIAO ESP32S3 Sense as the camera and control center, powered by the same cell. The model is parametric ([`power_camera.py`](power_camera.py), CadQuery). Nothing here has been printed or tried on the robot yet.

![Parts](print/preview_exploded.png)

![Rough place on the robot](print/preview_robot.png)

The grey ball and tail are only stand-ins for the robot's body, which has not been measured.

## Parts

| File | What it does | Sizes come from | Print now? |
| --- | --- | --- | --- |
| `camera_front`, `camera_back`, `camera_base` | Case for the ESP32 board, lens forward, USB-C on top, on a foot that tilts | Seeed's STEP model of the board | Yes |
| `battery_tray`, `battery_lid` | Closed holder for one protected 18650, up to 69.5 mm long | The cell's published size | Yes |
| `bay_plug` | Goes in the battery bay like the Parrot pack and carries the tray | Published pack size 44 x 26 x 10 mm. Contacts and neck are **estimates from photos** | Only as a fit test |

Print in PETG, 0.2 mm layers, 4 perimeters. Only `bay_plug` needs supports. The parts weigh about 56 g and the cell 48 g; the robot weighs 180 g and loses its 16 g pack.

## What the pictures show

| Source | Finding |
| --- | --- |
| [FCC internal photo](https://fccid.io/RKXJUMPINGSUMO/Internal-Photos/Internal-Photos-2365578) (first page only; the site blocks the PDF for programs) | Label "DC 3.7 V, 2 A max, use only with Parrot battery". Three upright contact blades next to the power button, to the right of the middle. Micro-USB in front of the button |
| [FCC external photo](https://fccid.io/RKXJUMPINGSUMO/External-Photos/External-Photos-2365577) (first page) and the owner's photos of 2026-12-20 | An opening in the tail, where the pack appears to sit; the power button is the flexible round tab in front of it |
| [All About Circuits teardown](https://www.allaboutcircuits.com/news/teardown-tuesday-sumo-jumping-robot/) | Pack: one LiPo cell, 3.7 V 550 mAh, 15C, charge at 1 A max, three grooves at one end, off centre. Two boards; motor driver DRV8333. The stock camera is a separate module on a 24-way ribbon cable that plugs into the Wi-Fi board |
| [Replacement pack](https://batteriesamerica.com/products/cs-pat100rx-battery-for-parrot-rolling-spider-jumping-sumo-minidrone-jumping-sumo-and-others-replaces-parrot-rolling-spider-rolling-spider-rolling-spider-and-others) | 44 x 26 x 10 mm |
| [Seeed's board model](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started) | 21 x 17.8 x 15 mm. Streaming from a battery: 155 mA on average, 366 mA at peak |

No official drawing or 3D model of the robot was found. The Gazebo model `forthtemple/rossumo-gazebo` uses only simple spheres and cylinders.

## Wiring

```
18650 +  --- 5 A fuse ---+--- robot contact +
                         +--- small 2-pin plug --- XIAO BAT+
18650 -  ----------------+--- robot contact -
                         +--- small 2-pin plug --- XIAO BAT-
robot contact 3: unknown, see below
```

- **One cell only** (3.7 V, 4.2 V when full), protected, rated for 5 A or more. Never two cells in series.
- **Contact order is unknown.** Measure it on a charged Parrot pack before soldering anything.
- **The third contact is unknown.** It may be a temperature or ID signal. Measure voltage and resistance from it to minus. Without the right value the robot may refuse to start or to charge.
- **The board has no reverse protection that we know of.** On the XIAO, BAT minus is the pad nearer the USB port. Check with a meter first.
- **Never have both USB ports plugged in at once.** Each has its own charger, and both would feed the same cell. Best: take the cell out and charge it in an 18650 charger.
- Unplug the 2-pin plug when not in use. The board draws current even when the robot is off.

The plus end of the tray has a 9 mm opening, so only a button top reaches the plate there. A cell put in backwards should make no contact. Test that with a meter.

## Control center

The first step keeps the robot's own board: the ESP32 joins the robot's Wi-Fi and sends the same commands as our Python code, so the motors need no rewiring. The board has 2.4 GHz only, so the robot must be on a 2.4 GHz channel. No firmware for it exists yet. The rules in [AGENTS.md](../../AGENTS.md) apply to it too: stop when unsure, no jumps, bench tests before the cat.

## Measure before printing the plug for real

1. Pack length, width and thickness, with calipers (`pack_l`, `pack_w`, `pack_h`).
2. The three grooves: distance between them, their width, and the distance from the middle groove to the pack's edge (`pin_pitch`, `pin_slot`, `pin_offset`).
3. The opening above the pack: length, width and depth to the pack (`neck_l`, `neck_w`, `neck_h`), and how far its centre is from the pack's centre (`neck_x`).
4. The tail's width for the zip ties (`tie_y` is half of it plus 2).

Then rebuild:

```bash
pip install cadquery
python hardware/power-camera/power_camera.py --set pack_h=9.8 --set pin_pitch=2.1
python hardware/power-camera/power_camera.py --board "path/to/Seeed Studio XIAO-ESP32-S3-Sense.step"
```

The build stops if parts overlap each other, the cell, the board, or the wheels and [wheel guards](../wheel-guards/README.md). The place on the robot is an estimate, so that last check is only a first look. Results: [`print/report.txt`](print/report.txt).

## Assembly

Hardware: 4 x M2 x 8 self-tapping screws, 4 x M3 x 12 and 1 x M3 x 16 screws with nuts, a plus plate and a minus spring for an 18650 (up to 14 x 14 mm), VHB tape, 2 zip ties.

1. Bolt the tray to the plug through its floor, nuts underneath.
2. Slide the contact plates into the end slots and lead the wires through the groove under the cell and down the middle hole. The ESP32 lead goes out of the side.
3. Put the board in the front half, lens in the ring, lead and antenna out of the bottom, and screw on the back.
4. Tape the foot to the front of the body. Keep the power button, the robot's USB port and the body's vents free. Tilt, then tighten.
5. Put the plug in the bay and pass the zip ties through the flange and around the tail.

## Before Tiri

- The weight sits behind the axle, so expect more drag on the tail and a longer stop. Repeat the bench tests.
- Keep the jump off.
- No wire may be within reach of teeth. Check that the lid is screwed on, and that the holder and the board stay cool to the touch in a 30-minute bench run.
- Take the cell out if it is dented, chewed or warm.
