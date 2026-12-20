import sys, math
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import cadquery as cq
import wheel_guards as wg
p = wg.Params()
parts = wg.build(p)
def tris(shape, tol=0.8):
    v, t = shape.val().tessellate(tol, 0.5)
    v = [(a.x, a.y, a.z) for a in v]
    return [[v[i] for i in tri] for tri in t]
# ghost wheels (tread rings + spokes plane) in robot coords
ghost = []
for side in (1, -1):
    y0 = side * (p.track_outer/2 - p.wheel_w/2)
    ring = cq.Workplane("XZ").circle(p.r_wheel).circle(p.r_wheel - 6).extrude(p.wheel_w/2, both=True).translate((0, y0, 0))
    ghost.append(ring)
boot_r = parts['tire_boot'].rotate((0,0,0),(1,0,0),-90)
fig = plt.figure(figsize=(14, 7))
views = [(20, -60, 'three-quarter'), (0, 0, 'front'), (0, -90, 'side')]
for i, (el, az, title) in enumerate(views):
    ax = fig.add_subplot(1, 3, i+1, projection='3d')
    for g in ghost:
        ax.add_collection3d(Poly3DCollection(tris(g), facecolor=(0.2,0.2,0.2,0.35), edgecolor='none'))
    for name, col in (('fender_right', (0.3,0.6,0.9,0.75)), ('fender_left', (0.3,0.6,0.9,0.75)), ('bridge', (0.95,0.6,0.2,0.9))):
        ax.add_collection3d(Poly3DCollection(tris(parts[name]), facecolor=col, edgecolor=(0,0,0,0.05), linewidth=0.1))
    ax.set_xlim(-110, 110); ax.set_ylim(-110, 110); ax.set_zlim(-70, 70)
    ax.set_box_aspect((1,1,0.64)); ax.view_init(el, az); ax.set_title(title); ax.set_axis_off()
plt.tight_layout(); plt.savefig(sys.argv[1], dpi=110)
