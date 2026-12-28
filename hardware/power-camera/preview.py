"""Render the preview pictures. Usage: python hardware/power-camera/preview.py [--board STEP] [--out DIR]"""
import argparse
import sys
from pathlib import Path

import cadquery as cq
import vtk

import power_camera as pc
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wheel-guards"))
import wheel_guards as wg

ORANGE, DARK, GREY, BLUE, GREEN, PALE = ((.95, .55, .15), (.22, .24, .27), (.72, .74, .77),
                                        (.3, .55, .85), (.2, .6, .35), (.85, .87, .9))


def actor(shape, color):
    verts, tris = shape.val().tessellate(0.08, 0.2) if shape.solids().size() == 1 else cq_compound(shape)
    pts, cells = vtk.vtkPoints(), vtk.vtkCellArray()
    for v in verts:
        pts.InsertNextPoint(v.x, v.y, v.z)
    for t in tris:
        cells.InsertNextCell(3, t)
    pd = vtk.vtkPolyData()
    pd.SetPoints(pts)
    pd.SetPolys(cells)
    n = vtk.vtkPolyDataNormals()
    n.SetInputData(pd)
    n.SetFeatureAngle(30)
    m = vtk.vtkPolyDataMapper()
    m.SetInputConnection(n.GetOutputPort())
    a = vtk.vtkActor()
    a.SetMapper(m)
    a.GetProperty().SetColor(color)
    a.GetProperty().SetSpecular(0.15)
    return a


def cq_compound(shape):
    return cq.Compound.makeCompound(shape.solids().vals()).tessellate(0.15, 0.3)


def render(path, views, size=(1600, 900)):
    """views: list of (function returning actors, camera direction, zoom)."""
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetSize(*size)
    win.SetMultiSamples(8)
    for i, (actors, direction, zoom) in enumerate(views):
        r = vtk.vtkRenderer()
        r.SetViewport(i / len(views), 0, (i + 1) / len(views), 1)
        r.SetBackground(1, 1, 1)
        for a in actors():        # fresh actors for each view: VTK does not share them well
            r.AddActor(a)
        cam = r.GetActiveCamera()
        cam.SetFocalPoint(0, 0, 0)
        cam.SetPosition(*direction)
        cam.SetViewUp(0, 0, 1)
        r.ResetCamera()
        cam.Zoom(zoom)
        r.ResetCameraClippingRange()
        win.AddRenderer(r)
    win.Render()
    grab = vtk.vtkWindowToImageFilter()
    grab.SetInput(win)
    grab.ReadFrontBufferOff()
    w = vtk.vtkPNGWriter()
    w.SetFileName(str(path))
    w.SetInputConnection(grab.GetOutputPort())
    w.Write()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board")
    ap.add_argument("--out", default=str(Path(__file__).parent / "print"))
    args = ap.parse_args()
    out, p = Path(args.out), pc.Params()
    parts = pc.build(p)
    placed = {n: pc.place(p, n, s) for n, s in parts.items()}
    cell = pc.place(p, "cell", pc.cell_solid(p))
    colors = {"camera_front": ORANGE, "camera_back": DARK, "camera_base": GREY,
              "battery_tray": ORANGE, "battery_lid": DARK, "bay_plug": BLUE}
    g = wg.Params()
    # Stand-in for the robot: wheels at the measured size, body only roughly.
    ghosts = []
    for s in (1, -1):
        a, b = sorted((s * g.y_wheel_in, s * g.y_wheel_out))
        ghosts.append((pc.ycyl(g.r_wheel, a, b).cut(pc.ycyl(g.r_wheel - 14, a - 1, b + 1)), DARK))
    body = cq.Workplane("XY").sphere(34).translate((8, 0, 0)).union(pc.box(-68, 0, -15, 15, 22, 36))
    body = body.cut(pc.box(-69, -50, -10, 10, 30, 40))
    ghosts.append((body, PALE))
    shapes = ghosts + [(s, colors[n]) for n, s in placed.items()] + [(cell, GREEN)]

    def robot():
        return [actor(*x) for x in shapes]

    render(out / "preview_robot.png", [(robot, (1, .9, .6), 1.25), (robot, (-1, .9, .9), 1.25)])
    # Exploded views
    bat = [actor(parts["bay_plug"].translate((0, 0, -30)), BLUE),
           actor(parts["battery_tray"].translate((p.neck_x, 0, 10)), ORANGE),
           actor(pc.cell_solid(p).translate((p.neck_x, 0, 42)), GREEN),
           actor(parts["battery_lid"].translate((p.neck_x, 0, 68)), DARK)]
    lx, lz = pc.lug_centre(p)
    cam = [actor(parts["camera_front"].translate((14, 0, 0)), ORANGE),
           actor(parts["camera_back"].translate((-22, 0, 0)), DARK),
           actor(parts["camera_base"].translate((lx + 14, 0, lz - 30)), GREY)]
    if args.board:
        cam.append(actor(pc.load_board(args.board).translate((-4, 0, 0)), GREEN))
    render(out / "preview_exploded.png", [(lambda: bat, (1, -.9, .5), .95), (lambda: cam, (.9, 1, .5), 1.0)])


if __name__ == "__main__":
    main()
