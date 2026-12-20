"""Parametric bite guards for the Parrot Jumping Sumo wheels.

Run:  python hardware/wheel-guards/wheel_guards.py [--out DIR] [--set name=value ...]
Needs CadQuery 2.4+ (pip install cadquery). Writes 3MF (default for slicers),
STL and STEP for each part, already in print orientation, and prints a fit
report with masses.

Coordinates while modelling: robot centre at the origin, X forward, Y to the
robot's right along the axle, Z up, axle at Z = 0. Every size is in mm.

Parts
  tire_boot      TPU 95A sleeve over the foam tread (print 2)
  fender_right   PETG shroud over the top, front and back of the right wheel
  fender_left    mirror of fender_right
  bridge         PETG splice joining both fenders over the body, with a foot
                 that sits on the body top on VHB tape
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import cadquery as cq

MODEL_VERSION = "0.2.0"   # bump per docs/RELEASES.md when printed geometry changes


@dataclass
class Params:
    # ---- Robot (from Andrey's tape photos 2026-12-20; verify with calipers) ----
    wheel_d: float = 115.0        # tread outer diameter, ~4.5 in on the tape (Parrot lists robot height 110 mm)
    wheel_w: float = 26.0         # tread width, ~1 in on the tape
    track_outer: float = 188.0    # outside face to outside face, wheels EXTENDED as photographed
                                  # (Parrot: 185 extended, 143 retracted -> --set track_outer=143)
    body_top_z: float = 38.0      # body top above the axle (ESTIMATE); sets the bridge foot height
    # ---- Tire boot (TPU 95A) ----
    boot_t: float = 1.6           # tread thickness: 4 perimeters at 0.4 mm
    boot_squeeze: float = 0.8     # inner radius smaller than the foam by this much, so it grips
    boot_lip: float = 3.0         # how far the side lips reach in over the tread edges
    boot_lip_t: float = 1.2
    # ---- Fender (PETG) ----
    clear: float = 3.0            # gap to the booted tread and to the wheel face. Keep under 4 mm.
    wall: float = 2.0             # 5 perimeters at 0.4 mm
    lip_t: float = 1.6            # outer side plate: covers the open wheel and its spokes
    ground_clear: float = 10.0    # side plate stops this far above the floor
    front_deg: float = -15.0      # fender start, degrees from forward-horizontal (negative = below)
    rear_deg: float = 195.0       # fender end (180 = rear horizontal)
    # ---- Joint between fenders and bridge: "snap" (tool-free latch) or "screw" (4 x M3) ----
    joint: str = "snap"
    snap_root: float = 6.0        # latch tongue starts this far from the centre line
    snap_len: float = 15.0        # tongue length (longer = softer click, less strain)
    snap_w: float = 8.0
    snap_t: float = 2.0           # tongue thickness
    barb_h: float = 1.2           # how far the barb pokes up into the strap window
    snap_slot: float = 0.8        # cut around the tongue
    fit_c: float = 0.3            # sliding clearance in the rails
    rail_w: float = 3.5
    dovetail: float = 1.5         # 45 degree chamfer on the strap edges that the rails hold
    stop_half: float = 2.0        # centre stop block the straps butt against
    # ---- Bridge ----
    tab_w: float = 22.0           # width (front to back) of the top strap
    tab_t: float = 3.5
    strap_overlap: float = 12.0   # how far the strap runs onto the fender crown
    hole_d: float = 3.4           # M3 clearance
    hole_offsets: tuple = (20.0, 34.0)   # hole distance from the robot centre line, per side
    slot_len: float = 10.0        # bridge slots allow +/-5 mm track adjustment per side
    edge_r: float = 1.0           # outer edge fillet

    @property
    def r_wheel(self):
        return self.wheel_d / 2

    @property
    def r_boot(self):
        return self.r_wheel - self.boot_squeeze + self.boot_t

    @property
    def r_in(self):
        return self.r_boot + self.clear

    @property
    def r_out(self):
        return self.r_in + self.wall

    @property
    def y_wheel_out(self):
        return self.track_outer / 2

    @property
    def y_wheel_in(self):
        return self.track_outer / 2 - self.wheel_w


def _sector_prism(r_in, r_out, a0, a1, y0, y1):
    """Annular sector in the XZ plane (angles from +X toward +Z), spanning Y y0..y1."""
    def pt(r, a):
        a = math.radians(a)
        return (r * math.cos(a), r * math.sin(a))
    am = (a0 + a1) / 2
    # Workplane XY: (x, y2d) extruded along +Z by h; rotating about X by +90
    # maps (x, y2d, h) -> (x, -h, y2d). Extruding downward puts the part at +Y.
    solid = (cq.Workplane("XY").moveTo(*pt(r_out, a0)).threePointArc(pt(r_out, am), pt(r_out, a1))
             .lineTo(*pt(r_in, a1)).threePointArc(pt(r_in, am), pt(r_in, a0)).close()
             .extrude(-(y1 - y0)))
    return solid.rotate((0, 0, 0), (1, 0, 0), 90).translate((0, y0, 0))


def _ring(r_in, r_out, y0, y1):
    return (cq.Workplane("XZ").circle(r_out).circle(r_in).extrude(-(y1 - y0))
            .translate((0, y0, 0)))


def tire_boot(p: Params):
    """Band over the tread plus a lip on each side. Modelled with its axis on Z."""
    r_band_in = p.r_wheel - p.boot_squeeze
    r_band_out = r_band_in + p.boot_t
    h = p.wheel_w + 2 * p.boot_lip_t
    band = cq.Workplane("XY").circle(r_band_out).circle(r_band_in).extrude(h)
    bottom_lip = (cq.Workplane("XY").circle(r_band_out).circle(r_band_in - p.boot_lip)
                  .extrude(p.boot_lip_t))
    # Top lip as a 45 degree cone so it prints without support.
    top_lip = (cq.Workplane("XZ")
               .polyline([(r_band_in - p.boot_lip, h), (r_band_out, h),
                          (r_band_out, h - p.boot_lip - p.boot_lip_t),
                          (r_band_in, h - p.boot_lip - p.boot_lip_t),
                          (r_band_in - p.boot_lip, h - p.boot_lip_t)])
               .close().revolve(360, (0, 0, 0), (0, 1, 0)))
    return band.union(bottom_lip).union(top_lip)


def fender_right(p: Params):
    y_in, y_wo = p.y_wheel_in, p.y_wheel_out
    y_out = y_wo + p.clear
    shell = _sector_prism(p.r_in, p.r_out, p.front_deg, p.rear_deg, y_in, y_out + p.lip_t)
    # Fixed side plate over the whole outer face: the wheels are open rings with
    # thin spokes, so a paw could otherwise reach inside. Flat bottom edge
    # ground_clear above the floor (floor is at z = -r_boot).
    z_min = -p.r_boot + p.ground_clear
    lip = _ring(0, p.r_out, y_out, y_out + p.lip_t)
    lip = lip.cut(cq.Workplane("XY").box(4 * p.r_out, 4 * p.track_outer, 2 * p.r_out)
                  .translate((0, 0, z_min - p.r_out)))
    # Top strap: from the centre line onto the fender crown.
    z0 = p.r_out - 1.0
    y_strap_end = y_in + p.strap_overlap
    if p.joint == "snap":
        # Dovetail-edged strap that slides into the bridge rails from outside.
        hw, dv = p.tab_w / 2, p.dovetail
        y_start = p.stop_half + p.fit_c
        strap = (cq.Workplane("XZ")
                 .polyline([(-hw, z0), (hw, z0), (hw, z0 + p.tab_t - dv), (hw - dv, z0 + p.tab_t),
                            (-hw + dv, z0 + p.tab_t), (-hw, z0 + p.tab_t - dv)]).close()
                 .extrude(-(y_strap_end - y_start)).translate((0, y_start, 0)))
    else:
        strap = (cq.Workplane("XY").box(p.tab_w, y_strap_end - 0.5, p.tab_t, centered=(True, False, False))
                 .translate((0, 0.5, z0)))
    # Fill the gap between the flat strap and the curved crown.
    web = (cq.Workplane("XY").box(p.tab_w, p.strap_overlap, p.r_out - p.r_in + 1.0,
                                  centered=(True, False, False))
           .translate((0, y_in, p.r_in + 0.01)))
    web = web.cut(_ring(0, p.r_in, y_in - 1, y_out + p.lip_t + 1))
    # Round the outside edges part by part (one fillet over the merged solid fails).
    pieces = {"shell": shell, "lip": lip, "strap": strap}
    radii = {"shell": min(0.8, p.wall * 0.45), "lip": min(0.7, p.lip_t * 0.45),
             "strap": min(1.0, p.tab_t * 0.3)}
    for nm, r in radii.items():
        try:
            if nm == "strap" and p.joint == "snap":
                # Keep the dovetail edges crisp for the rails; round only the strap ends.
                pieces[nm] = pieces[nm].edges("not |Y").fillet(0.4)
            else:
                pieces[nm] = pieces[nm].edges().fillet(r)
            FILLETED.add(f"fender {nm}")
        except Exception:
            pass
    shell, lip, strap = pieces["shell"], pieces["lip"], pieces["strap"]
    part = shell.union(lip).union(strap).union(web)
    if p.joint == "snap":
        # Window the latch barb clicks into. Release: press the barb down
        # through the window with a small screwdriver and slide the fender out.
        tip = p.snap_root + p.snap_len
        win = (cq.Workplane("XY").box(p.snap_w + 0.8, 3.8, p.tab_t + 4, centered=(True, False, True))
               .translate((0, tip - 3.3, z0 + p.tab_t / 2)))
        return part.cut(win)
    for off in p.hole_offsets:
        hole = (cq.Workplane("XY").circle(p.hole_d / 2).extrude(p.tab_t + 4)
                .translate((0, off, z0 - 2)))
        part = part.cut(hole)
    return part


def fender_left(p: Params):
    return fender_right(p).mirror("XZ")


def bridge(p: Params):
    return bridge_snap(p) if p.joint == "snap" else bridge_screw(p)


def bridge_snap(p: Params):
    """Plate with dovetail rails, a centre stop and one latch tongue per side, plus the foot.

    Each fender strap slides in from outside along the rails, pushes the barb
    down, and the barb clicks up into the strap window. The barb's square back
    face stops the strap from sliding out; the rails stop it lifting; the
    centre stop stops it sliding further in.
    """
    zt = p.r_out - 1.0                       # strap underside = plate top
    t, c, dv = p.tab_t, p.fit_c, p.dovetail
    hw = p.tab_w / 2
    inner = hw + c
    wb = 2 * (inner + p.rail_w)
    a, ln, w, sl = p.snap_root, p.snap_len, p.snap_w, p.snap_slot
    half_len = a + ln + sl + 4
    plate = cq.Workplane("XY").box(wb, 2 * half_len, t).translate((0, 0, zt - t / 2))
    try:
        plate = plate.edges("|Z").fillet(1.0)
        FILLETED.add("bridge plate")
    except Exception:
        pass
    top = zt + t + 1.2
    rail_r = (cq.Workplane("XZ")
              .polyline([(inner, zt - 0.01), (inner + p.rail_w, zt - 0.01), (inner + p.rail_w, top),
                         (hw - dv + c, top), (hw - dv + c, zt + t), (inner, zt + t - dv)]).close()
              .extrude(half_len, both=True))
    try:
        rail_r = rail_r.edges("|Y").fillet(0.4)
    except Exception:
        pass
    part = plate.union(rail_r).union(rail_r.mirror("YZ"))
    stop = cq.Workplane("XY").box(2 * inner, 2 * p.stop_half, t).translate((0, 0, zt + t / 2))
    part = part.union(stop)
    for side in (1, -1):
        def m(shape):
            return shape if side > 0 else shape.mirror("XZ")
        cut = (cq.Workplane("XY").box(w + 2 * sl, ln + sl, t + 2, centered=(True, False, True))
               .translate((0, a, zt - t / 2)))
        tongue = cq.Workplane("XY").box(w, ln, t + 2, centered=(True, False, True)).translate((0, a, zt - t / 2))
        thin = (cq.Workplane("XY").box(w + 2 * sl, ln + sl + 2, t, centered=(True, False, False))
                .translate((0, a - 2, zt - t - p.snap_t)))
        part = part.cut(m(cut.cut(tongue))).cut(m(thin))
        tip = a + ln
        barb = (cq.Workplane("YZ")
                .polyline([(tip - 3, zt - 0.01), (tip, zt - 0.01), (tip, zt + 0.2),
                           (tip - 2, zt + p.barb_h), (tip - 3, zt + p.barb_h)]).close()
                .extrude(w / 2, both=True))
        part = part.union(m(barb))
    foot_h = zt - t - p.body_top_z
    if foot_h > 0.5:
        foot = (cq.Workplane("XY").box(wb - 2, 2 * (a - 1.5), foot_h)
                .translate((0, 0, p.body_top_z + foot_h / 2)))
        try:
            foot = foot.edges("|Z").fillet(1.5)
        except Exception:
            pass
        part = part.union(foot)
    return part


def snap_numbers(p: Params):
    """Strain at the tongue root and the force to click it in (PETG, E ~ 2000 MPa)."""
    strain = 1.5 * p.snap_t * p.barb_h / p.snap_len ** 2
    inertia = p.snap_w * p.snap_t ** 3 / 12
    force = 3 * 2000 * inertia * p.barb_h / p.snap_len ** 3
    return strain, force


def bridge_screw(p: Params):
    """Splice under both straps with slotted holes, plus a foot down to the body top."""
    z_top = p.r_out - 1.0            # underside of the straps
    span = 2 * (max(p.hole_offsets) + p.slot_len / 2 + 5)
    plate = (cq.Workplane("XY").box(p.tab_w, span, p.tab_t)
             .translate((0, 0, z_top - p.tab_t / 2)))
    try:
        plate = plate.edges().fillet(min(1.0, p.tab_t * 0.3))
        FILLETED.add("bridge plate")
    except Exception:
        pass
    for side in (1, -1):
        for off in p.hole_offsets:
            slot = (cq.Workplane("XY").slot2D(p.slot_len + p.hole_d, p.hole_d, angle=90)
                    .extrude(p.tab_t + 2).translate((0, side * off, z_top - p.tab_t - 1)))
            plate = plate.cut(slot)
    foot_h = z_top - p.tab_t - p.body_top_z
    if foot_h > 0.5:
        foot = (cq.Workplane("XY").box(p.tab_w - 4, 2 * (min(p.hole_offsets) - p.slot_len / 2 - 4), foot_h)
                .translate((0, 0, p.body_top_z + foot_h / 2)))
        try:
            foot = foot.edges("|Z").fillet(3)
        except Exception:
            pass
        plate = plate.union(foot)
    return plate


def print_orientation(name, shape, p: Params):
    """Rotate each part so its flat face is on the bed, then drop it to Z = 0."""
    if name == "fender_right":      # side plate on the bed: +Y goes to -Z
        shape = shape.rotate((0, 0, 0), (1, 0, 0), -90)
    elif name == "fender_left":     # side plate (-Y) goes to -Z
        shape = shape.rotate((0, 0, 0), (1, 0, 0), 90)
    elif name == "bridge" and p.joint != "snap":   # plate on the bed, foot up
        shape = shape.rotate((0, 0, 0), (1, 0, 0), 180)
    # The snap bridge prints as used (foot on the bed) with supports under the plate,
    # so the rails, stop and barbs need no support.
    bb = shape.val().BoundingBox()
    return shape.translate((-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin))


FILLETED: set = set()

DENSITY = {"tire_boot": 1.21, "fender_right": 1.27, "fender_left": 1.27, "bridge": 1.27}


def build(p: Params):
    return {"tire_boot": tire_boot(p), "fender_right": fender_right(p),
            "fender_left": fender_left(p), "bridge": bridge(p)}


def report(p: Params, parts):
    lines = []
    total = 0.0
    for name, shape in parts.items():
        vol = shape.val().Volume() / 1000.0
        count = 2 if name == "tire_boot" else 1
        grams = vol * DENSITY[name] * count
        total += grams
        bb = shape.val().BoundingBox()
        lines.append(f"{name:13s} x{count}  {grams:5.1f} g  bbox {bb.xlen:.1f} x {bb.ylen:.1f} x {bb.zlen:.1f} mm")
    lines.append(f"total guards      {total:5.1f} g (solid; slicer weight is similar at 100% infill)")
    lines.append(f"booted tread OD   {2 * p.r_boot:.1f} mm; fender inner radius {p.r_in:.1f} mm; "
                 f"radial clearance {p.r_in - p.r_boot:.1f} mm")
    lines.append(f"overall width     {2 * (p.y_wheel_out + p.clear + p.lip_t):.1f} mm "
                 f"(robot {p.track_outer:.0f} mm); height {p.r_wheel + p.r_out + p.tab_t - 1:.1f} mm "
                 f"(robot {p.wheel_d:.0f} mm)")
    want = ["fender shell", "fender lip", "fender strap", "bridge plate"]
    missing = [w for w in want if w not in FILLETED]
    lines.append("edge fillets      " + ("all outside edges rounded" if not missing
                                          else "NOT rounded: " + ", ".join(missing) + " - break those edges by hand"))
    if p.joint == "snap":
        strain, force = snap_numbers(p)
        lines.append(f"latch             tongue {p.snap_len:.0f} x {p.snap_w:.0f} x {p.snap_t:.1f} mm, barb {p.barb_h:.1f} mm: "
                     f"root strain {strain * 100:.1f} % (PETG keep under 2.5 %), click-in force ~{force:.0f} N")
    else:
        lines.append("joint             4 x M3 screws in slots")
    lines.append(f"side plate to wheel face {p.clear:.1f} mm; plate bottom {p.ground_clear:.1f} mm above the floor")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(Path(__file__).parent / "print"))
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                    help="override a parameter, e.g. --set wheel_d=108")
    ap.add_argument("--formats", default="3mf,stl,step")
    args = ap.parse_args()
    p = Params()
    types = {f.name: f.type for f in fields(Params)}
    for kv in args.set:
        k, v = kv.split("=", 1)
        if k not in types:
            raise SystemExit(f"unknown parameter {k}")
        if k == "hole_offsets":
            setattr(p, k, tuple(float(x) for x in v.split(",")))
        elif k == "joint":
            if v not in ("snap", "screw"):
                raise SystemExit("joint must be snap or screw")
            p.joint = v
        else:
            setattr(p, k, float(v))
    if p.clear >= 4.0:
        raise SystemExit("clear must stay under 4 mm so a claw or tooth cannot enter the gap")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    parts = build(p)
    for name, shape in parts.items():
        oriented = print_orientation(name, shape, p)
        for fmt in args.formats.split(","):
            fmt = fmt.strip().lower()
            path = out / f"{name}.{fmt}"
            if fmt == "3mf":
                cq.exporters.export(oriented, str(path), exportType="3MF", tolerance=0.05, angularTolerance=0.1)
            elif fmt == "stl":
                cq.exporters.export(oriented, str(path), tolerance=0.05, angularTolerance=0.1)
            elif fmt == "step":
                cq.exporters.export(shape, str(path))   # STEP stays in robot coordinates for CAD import
    # Whole set in robot coordinates, for a visual fit check in any viewer.
    assy = cq.Assembly()
    for name, shape in parts.items():
        if name == "tire_boot":
            for side in (1, -1):
                y0 = side * (p.y_wheel_out - p.wheel_w / 2) - (p.wheel_w / 2 + p.boot_lip_t)
                assy.add(shape.rotate((0, 0, 0), (1, 0, 0), -90).translate((0, y0 + p.wheel_w + 2 * p.boot_lip_t, 0)),
                         name=f"tire_boot_{'right' if side > 0 else 'left'}")
        else:
            assy.add(shape, name=name)
    assy.save(str(out / "assembly_robot_coords.step"))
    (out / "params.json").write_text(json.dumps({"model_version": MODEL_VERSION, **asdict(p)}, indent=2))
    text = report(p, parts)
    (out / "report.txt").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
