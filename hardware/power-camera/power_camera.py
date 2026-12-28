"""Parametric 18650 battery holder and XIAO ESP32S3 Sense camera case for the Jumping Sumo.

Run:  python hardware/power-camera/power_camera.py [--out DIR] [--set name=value ...] [--board STEP]
Needs CadQuery 2.4+ (pip install cadquery). Writes 3MF in print orientation and
STEP in part coordinates, then checks that the cell, the wheels and the wheel
guards (and the board, with --board) do not touch the printed parts.

Every size is in mm. X points forward, Y to the robot's right, Z up.

Parts
  camera_front   case front with the lens opening and the tilt lug
  camera_back    lid that clamps the board, 2 x M2 self-tapping screws
  camera_base    tilt foot for VHB tape, 1 x M3 screw and nut
  battery_tray   holds one protected 18650 cell across the robot
  battery_lid    closes the tray, 2 x M2 self-tapping screws
  bay_plug       same outside size as the Parrot pack; carries the tray
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import cadquery as cq

MODEL_VERSION = "0.1.0"   # bump per docs/RELEASES.md when printed geometry changes


@dataclass
class Params:
    # ---- Cell: protected button-top 18650 ----
    cell_d: float = 18.6
    cell_l: float = 69.5          # longest cell that fits (Orbtronic protected: 68.9)
    cell_c: float = 0.8           # added to the diameter for a loose fit
    spring: float = 6.0           # room for the compressed spring at the minus end
    plate_t: float = 1.0          # slot for the metal contact plates
    rim: float = 1.2              # plastic in front of the plus plate: only a button top reaches it
    button_d: float = 9.0
    wall: float = 2.2
    floor: float = 4.0
    # ---- Parrot battery bay (published pack size 44 x 26 x 10; contacts ESTIMATED from photos) ----
    pack_l: float = 44.0
    pack_w: float = 26.0
    pack_h: float = 10.0
    pack_c: float = 0.4           # the plug is this much smaller than the pack
    pin_pitch: float = 2.0        # ESTIMATE
    pin_offset: float = 3.5       # ESTIMATE, middle contact from the pack's centre line
    pin_slot: float = 1.2         # ESTIMATE
    neck_x: float = -12.0         # ESTIMATE, centre of the opening above the pack
    neck_l: float = 14.0          # ESTIMATE
    neck_w: float = 18.0          # ESTIMATE
    neck_h: float = 6.0           # ESTIMATE, pack top to just above the tail frame
    tie_y: float = 16.0           # zip-tie slots, from the centre line
    # ---- Camera case ----
    board_c: float = 0.3          # gap around the board
    wire_room: float = 5.0        # behind the board, for the battery wires
    case_t: float = 2.0
    # ---- Where things sit on the robot, for the fit check only (ESTIMATES) ----
    bay_x: float = -45.0
    bay_z: float = 34.0
    cam_x: float = 30.0
    cam_z: float = 28.0

    @property
    def bore(self):
        return self.cell_d + self.cell_c

    @property
    def axis_z(self):
        return self.floor + self.bore / 2

    @property
    def inner_l(self):
        return self.plate_t + self.rim + self.cell_l + self.spring + self.plate_t

    @property
    def tray_l(self):
        return self.inner_l + 2 * self.wall

    @property
    def tray_w(self):
        return self.bore + 2 * self.wall

    @property
    def split_z(self):
        return self.axis_z + 3.0


def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def ycyl(r, y0, y1, x=0.0, z=0.0):
    return cq.Workplane("XZ").center(x, z).circle(r).extrude(-(y1 - y0)).translate((0, y0, 0))


def xcyl(r, x0, x1, y=0.0, z=0.0):
    return cq.Workplane("YZ").center(y, z).circle(r).extrude(x1 - x0).translate((x0, 0, 0))


def zcyl(r, z0, z1, x=0.0, y=0.0):
    return cq.Workplane("XY").center(x, y).circle(r).extrude(z1 - z0).translate((0, 0, z0))


def hexz(af, z0, z1, x=0.0, y=0.0):
    return cq.Workplane("XY").center(x, y).polygon(6, af / 0.866).extrude(z1 - z0).translate((0, 0, z0))


# ---------------------------------------------------------------- battery

FLANGE_SCREWS = ((8.5, 9.0), (8.5, -9.0), (-8.5, 9.0), (-8.5, -9.0))


def tray_stations(p: Params):
    """Y positions along the tray, plus end first (at -Y)."""
    y0 = -p.inner_l / 2
    plus = (y0, y0 + p.plate_t)
    cell = (plus[1] + p.rim, plus[1] + p.rim + p.cell_l)
    minus = (y0 + p.inner_l - p.plate_t, y0 + p.inner_l)
    return plus, cell, minus


def lid_ears(p: Params):
    return [(s * (p.tray_w / 2 + 2.4), -s * (p.tray_l / 2 - 12)) for s in (1, -1)]


def tray_outline(p: Params, z0, z1):
    body = box(-p.tray_w / 2, p.tray_w / 2, -p.tray_l / 2, p.tray_l / 2, z0, z1).edges("|Z").fillet(2.0)
    for x, y in lid_ears(p):
        inner = x - 5 if x > 0 else x + 5
        body = body.union(zcyl(3.4, z0, z1, x, y)).union(
            box(min(x, inner), max(x, inner), y - 3.4, y + 3.4, z0, z1))
    return body


def tray_cavity(p: Params):
    """Room for the cell, the spring and the two contact plates (used by tray and lid)."""
    plus, cell, minus = tray_stations(p)
    r, z = p.bore / 2, p.axis_z
    cav = ycyl(r, cell[0], minus[0], z=z)
    cav = cav.union(ycyl(p.button_d / 2, plus[1] - 0.01, cell[0] + 0.01, z=z))
    for a, b in (plus, minus):
        cav = cav.union(box(-7.5, 7.5, a, b, z - 7.5, z + 7.5))
    return cav


def battery_tray(p: Params):
    plus, cell, minus = tray_stations(p)
    part = tray_outline(p, 0, p.split_z).cut(tray_cavity(p))
    # Wire groove under the cell from both contact plates to the hole in the middle.
    part = part.cut(box(-1.5, 1.5, plus[0], minus[1], 1.6, p.axis_z - 5))
    part = part.cut(box(-4, 4, -4, 4, -1, p.axis_z - 5))
    # Side exit for the ESP32 lead, towards the front.
    part = part.cut(box(0, p.tray_w, 13, 17, 1.6, 4.6)).cut(box(-1.5, 3, -4, 17, 1.6, 4.6))
    for x, y in FLANGE_SCREWS:
        part = part.cut(zcyl(1.7, -1, p.axis_z, x, y)).cut(zcyl(3.2, 3.0, p.axis_z, x, y))
    for x, y in lid_ears(p):
        part = part.cut(zcyl(0.8, p.split_z - 9, p.split_z + 1, x, y))
    # "+" engraved on the outside at the plus end.
    f = -p.tray_l / 2
    for w, h in ((7, 1.8), (1.8, 7)):
        part = part.cut(box(-w / 2, w / 2, f - 1, f + 0.6, p.axis_z - 2 - h / 2, p.axis_z - 2 + h / 2))
    return part


def battery_lid(p: Params):
    top = p.axis_z + p.bore / 2 + p.wall
    body = box(-p.tray_w / 2, p.tray_w / 2, -p.tray_l / 2, p.tray_l / 2, p.split_z, top)
    body = body.edges(">Z and |Y").chamfer(4.0).edges("|Z").fillet(2.0)
    for x, y in lid_ears(p):
        inner = x - 5 if x > 0 else x + 5
        body = body.union(zcyl(3.4, p.split_z, p.split_z + 3, x, y)).union(
            box(min(x, inner), max(x, inner), y - 3.4, y + 3.4, p.split_z, p.split_z + 3))
    body = body.cut(tray_cavity(p))
    for x, y in lid_ears(p):
        body = body.cut(zcyl(1.15, p.split_z - 1, p.split_z + 4, x, y))
    # Vents, narrower than a claw.
    for y in (-18, -9, 0, 9, 18):
        body = body.cut(box(-5, 5, y - 0.75, y + 0.75, p.axis_z, top + 1))
    return body


def bay_plug(p: Params):
    """Pack-sized tray, open underneath, with a neck and a flange for the battery tray.

    Coordinates: pack centre at x = y = 0, pack top at z = 0, contacts at +X.
    """
    l, w, h = p.pack_l - p.pack_c, p.pack_w - p.pack_c, p.pack_h - p.pack_c
    body = box(-l / 2, l / 2, -w / 2, w / 2, -h, 0).edges("|Z").fillet(1.5)
    body = body.cut(box(-l / 2 + 1.8, l / 2 - 8, -w / 2 + 1.8, w / 2 - 1.8, -h - 1, -1.8))
    for i in (-1, 0, 1):
        y = p.pin_offset + i * p.pin_pitch
        body = body.cut(box(l / 2 - 5, l / 2 + 1, y - p.pin_slot / 2, y + p.pin_slot / 2, -h - 1, -h + 5.5))
    # Wire pocket between the slots and the hollow.
    body = body.cut(box(l / 2 - 9, l / 2 - 4.9, p.pin_offset - p.pin_pitch - 1, p.pin_offset + p.pin_pitch + 1,
                        -h - 1, -h + 5.5))
    x = p.neck_x
    z1, z2 = p.neck_h, p.neck_h + 4.0
    body = body.union(box(x - p.neck_l / 2, x + p.neck_l / 2, -p.neck_w / 2, p.neck_w / 2, -1, z1 + 0.5))
    flange = box(x - 12, x + 12, -p.tie_y - 4, p.tie_y + 4, z1, z2).edges("|Z").fillet(3.0)
    body = body.union(flange).cut(box(x - 4, x + 4, -4, 4, -5, z2 + 1))
    for dx, y in FLANGE_SCREWS:
        body = body.cut(zcyl(1.7, z1 - 1, z2 + 1, x + dx, y)).cut(hexz(5.8, z1 - 1, z1 + 2.4, x + dx, y))
    for dx in (-7, 7):
        for s in (1, -1):
            body = body.cut(box(x + dx - 2.6, x + dx + 2.6, s * p.tie_y - 1.1, s * p.tie_y + 1.1, z1 - 1, z2 + 1))
    return body


# ---------------------------------------------------------------- camera case
# Board coordinates come from Seeed's STEP file turned so that the lens looks
# along +X with the USB port on top: board back at x = -0.25, lens tip at 13.7,
# board y -8.9..8.9, z -9.0..12.3, camera flap up to z = 15.4.
LENS_Y, LENS_Z = -0.64, 8.75
EAR_Z = 2.0


def case_box(p: Params):
    y = 8.9 + p.board_c
    return dict(x_back=-0.25 - p.wire_room, x_front=10.35, y=y, z0=-9.0 - p.board_c - 0.2, z1=15.8)


def case_outline(p: Params, x0, x1):
    c, t = case_box(p), p.case_t
    body = box(x0, x1, -c["y"] - t, c["y"] + t, c["z0"] - t, c["z1"] + t).edges("|X").fillet(2.5)
    for s in (1, -1):
        ye = s * (c["y"] + t + 2.0)
        body = body.union(xcyl(3.2, x0, x1, ye, EAR_Z)).union(
            box(x0, x1, min(ye, ye - s * 3), max(ye, ye - s * 3), EAR_Z - 3.2, EAR_Z + 3.2))
    return body


def lug_centre(p: Params):
    c = case_box(p)
    return c["x_front"] + p.case_t - 5.0, c["z0"] - p.case_t - 6.0


def camera_front(p: Params):
    c, t = case_box(p), p.case_t
    xf = c["x_front"]
    part = case_outline(p, c["x_back"], xf + t)
    part = part.cut(box(c["x_back"] - 1, xf, -c["y"], c["y"], c["z0"], c["z1"]))
    # Lens: a raised ring keeps the glass 1 mm below the rim.
    part = part.union(xcyl(7.5, xf + t - 0.1, xf + t + 2.5, LENS_Y, LENS_Z))
    part = part.cut(xcyl(4.5, xf - 1, xf + t + 3, LENS_Y, LENS_Z))
    part = part.cut(cq.Workplane("YZ").center(LENS_Y, LENS_Z).circle(4.5).workplane(offset=3.2).circle(6.4)
                    .loft().translate((xf + 1.35, 0, 0)))
    # Rib that stops the camera connector, and columns that stop the board's top end.
    part = part.union(box(7.5, xf + 0.1, -6, 6, -8.3, -6.0))
    for s in (1, -1):
        a, b = sorted((s * 7.0, s * (c["y"] + 0.1)))
        part = part.union(box(-0.25, xf + 0.1, a, b, 12.6, c["z1"] + 0.1))
    # USB-C opening on top, wide enough for a plug's grip.
    part = part.cut(box(-1.2, 6.4, -6.3, 6.3, c["z1"] - 0.5, c["z1"] + t + 1))
    # Battery lead and antenna out of the bottom.
    part = part.cut(box(c["x_back"] - 1, c["x_back"] + 3.5, -4, 4, c["z0"] - t - 1, c["z0"] + 0.5))
    lx, lz = lug_centre(p)
    lug = ycyl(5.0, -2.5, 2.5, lx, lz).union(box(lx, lx + 5, -2.5, 2.5, lz, c["z0"] - t + 0.5))
    lug = lug.union(box(lx - 5, lx + 5, -2.5, 2.5, lz, c["z0"] - t + 0.5))
    part = part.union(lug).cut(ycyl(1.7, -4, 4, lx, lz))
    for s in (1, -1):
        part = part.cut(xcyl(0.8, c["x_back"] - 1, c["x_back"] + 9, s * (c["y"] + t + 2.0), EAR_Z))
    return part


def camera_back(p: Params):
    c, t = case_box(p), p.case_t
    x0, x1 = c["x_back"] - t, c["x_back"]
    part = case_outline(p, x0, x1)
    # Four posts press on the board's corners.
    for y in (-7.4, 7.4):
        for z in (-7.7, 11.0):
            part = part.union(box(x1 - 0.1, -0.25 - 0.2, y - 1.2, y + 1.2, z - 1.2, z + 1.2))
    for s in (1, -1):
        part = part.cut(xcyl(1.15, x0 - 1, x1 + 1, s * (c["y"] + t + 2.0), EAR_Z))
    for z in (-3, 1, 5):
        part = part.cut(box(x0 - 1, x1 + 1, -5.5, 5.5, z - 0.75, z + 0.75))
    return part


def camera_base(p: Params):
    """Tilt foot. Hole axis along Y at x = 0, z = 9; flat bottom at z = 0."""
    part = box(-13, 13, -13, 13, 0, 3).edges("|Z").fillet(4)
    for s in (1, -1):
        a, b = sorted((s * 2.7, s * 6.9))
        part = part.union(ycyl(5.0, a, b, 0, 9)).union(box(-5, 5, a, b, 2.5, 9))
    part = part.cut(ycyl(1.7, -10, 10, 0, 9))
    nut = cq.Workplane("XZ").polygon(6, 5.8 / 0.866).extrude(-3).translate((0, 4.5, 9))
    return part.cut(nut)


# ---------------------------------------------------------------- output

def build(p: Params):
    return {"camera_front": camera_front(p), "camera_back": camera_back(p), "camera_base": camera_base(p),
            "battery_tray": battery_tray(p), "battery_lid": battery_lid(p), "bay_plug": bay_plug(p)}


def print_orientation(name, s):
    if name == "camera_front":          # front face down
        s = s.rotate((0, 0, 0), (0, 1, 0), 90)
    elif name == "camera_back":         # outside face down, posts up
        s = s.rotate((0, 0, 0), (0, 1, 0), -90)
    elif name == "bay_plug":            # flange down
        s = s.rotate((0, 0, 0), (1, 0, 0), 180)
    bb = s.val().BoundingBox()
    return s.translate((-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin))


def place(p: Params, name, s):
    """Part coordinates to robot coordinates (axle at the origin); the position is an estimate."""
    if name in ("camera_front", "camera_back", "board"):
        lx, lz = lug_centre(p)
        return s.translate((p.cam_x - lx, 0, p.cam_z + 9 - lz))
    if name == "camera_base":
        return s.translate((p.cam_x, 0, p.cam_z))
    if name == "bay_plug":
        return s.translate((p.bay_x, 0, p.bay_z))
    return s.translate((p.bay_x + p.neck_x, 0, p.bay_z + p.neck_h + 4.0))


def cell_solid(p: Params):
    _, cell, _ = tray_stations(p)
    body = ycyl(p.cell_d / 2, cell[0], cell[1], z=p.axis_z)
    return body.union(ycyl(2.9, cell[0] - p.rim, cell[0] + 1, z=p.axis_z))


def load_board(path):
    return (cq.importers.importStep(path).rotate((0, 0, 0), (1, 1, 1), -120).translate((0, 6.11, 0)))


def overlap(a, b):
    return sum(s.intersect(t).Volume() for s in a.solids().vals() for t in b.solids().vals())


def fit_checks(p: Params, parts, board=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wheel-guards"))
    import wheel_guards as wg
    checks = {}
    cell = cell_solid(p)
    for n in ("battery_tray", "battery_lid"):
        checks[f"cell / {n}"] = overlap(parts[n], cell)
    checks["battery_tray / battery_lid"] = overlap(parts["battery_tray"], parts["battery_lid"])
    checks["camera_front / camera_back"] = overlap(parts["camera_front"], parts["camera_back"])
    if board is not None:
        for n in ("camera_front", "camera_back"):
            checks[f"board / {n}"] = overlap(parts[n], board)
    placed = {n: place(p, n, s) for n, s in parts.items()}
    checks["camera_front / camera_base"] = overlap(placed["camera_front"], placed["camera_base"])
    checks["battery_tray / bay_plug"] = overlap(placed["battery_tray"], placed["bay_plug"])
    for label, track in (("wheels out", 188.0), ("wheels in", 143.0)):
        g = wg.Params(track_outer=track)
        wheels = [ycyl(g.r_boot, *sorted((s * g.y_wheel_in, s * g.y_wheel_out))) for s in (1, -1)]
        guards = [wg.fender_right(g), wg.fender_left(g), wg.bridge(g)]
        for what, others in (("wheels", wheels), ("guards", guards)):
            checks[f"all parts / {what}, {label}"] = sum(overlap(a, b) for a in placed.values() for b in others)
    return checks


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(Path(__file__).parent / "print"))
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    ap.add_argument("--board", help="Seeed's XIAO ESP32S3 Sense STEP file, for the board fit check")
    args = ap.parse_args()
    p = Params()
    names = {f.name for f in fields(Params)}
    for kv in args.set:
        k, v = kv.split("=", 1)
        if k not in names:
            raise SystemExit(f"unknown parameter {k}")
        setattr(p, k, float(v))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    parts = build(p)
    lines, total = [], 0.0
    for name, s in parts.items():
        n = len(s.solids().vals())
        if n != 1 or not s.val().isValid():
            raise SystemExit(f"{name}: expected one valid solid, got {n}")
        grams = s.val().Volume() / 1000 * 1.27
        total += grams
        o = print_orientation(name, s)
        bb = o.val().BoundingBox()
        lines.append(f"{name:13s} {grams:5.1f} g  {bb.xlen:.1f} x {bb.ylen:.1f} x {bb.zlen:.1f} mm")
        cq.exporters.export(o, str(out / f"{name}.3mf"), exportType="3MF", tolerance=0.05, angularTolerance=0.1)
        cq.exporters.export(s, str(out / f"{name}.step"))
    lines.append(f"total         {total:5.1f} g solid PETG, plus about 48 g for the cell")
    bad = False
    for k, v in fit_checks(p, parts, load_board(args.board) if args.board else None).items():
        bad |= v > 0.5
        lines.append(f"{'OVERLAP' if v > 0.5 else 'clear  '} {k}" + (f" ({v:.1f} mm3)" if v > 0.5 else ""))
    (out / "params.json").write_text(json.dumps({"model_version": MODEL_VERSION, **asdict(p)}, indent=2) + "\n")
    (out / "report.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if bad:
        raise SystemExit("parts overlap")


if __name__ == "__main__":
    main()
