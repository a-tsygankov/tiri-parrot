import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import cadquery as cq, wheel_guards as wg
p = wg.Params(); parts = wg.build(p)
box = cq.Workplane("XY").box(60, 70, 40).translate((0, 18, p.r_out))
def tris(sh):
    v, t = sh.val().tessellate(0.2, 0.3); v = [(a.x, a.y, a.z) for a in v]
    return [[v[i] for i in tri] for tri in t]
fig = plt.figure(figsize=(14, 6))
for i, (pull, title) in enumerate(((0, 'latched'), (14, 'right fender pulled out 14 mm'))):
    ax = fig.add_subplot(1, 2, i + 1, projection='3d')
    ax.add_collection3d(Poly3DCollection(tris(parts['bridge']), facecolor=(0.95, 0.6, 0.2, 0.95), edgecolor=(0,0,0,0.15), linewidth=0.1))
    f = parts['fender_right'].translate((0, pull, 0)).intersect(box)
    ax.add_collection3d(Poly3DCollection(tris(f), facecolor=(0.3, 0.6, 0.9, 0.55), edgecolor=(0,0,0,0.1), linewidth=0.1))
    ax.set_xlim(-25, 25); ax.set_ylim(-5, 45); ax.set_zlim(35, 75); ax.view_init(35, -50); ax.set_title(title); ax.set_axis_off()
plt.tight_layout(); plt.savefig(sys.argv[1], dpi=110)
