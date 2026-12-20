import sys
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import wheel_guards as wg
p = wg.Params(); parts = wg.build(p)
fig = plt.figure(figsize=(14, 4.5))
for i, n in enumerate(['fender_right', 'bridge', 'tire_boot']):
    o = wg.print_orientation(n, parts[n], p)
    v, t = o.val().tessellate(0.6, 0.5)
    v = [(a.x, a.y, a.z) for a in v]
    ax = fig.add_subplot(1, 3, i+1, projection='3d')
    ax.add_collection3d(Poly3DCollection([[v[j] for j in tri] for tri in t], facecolor=(0.3,0.6,0.9,0.8), edgecolor=(0,0,0,0.05), linewidth=0.1))
    bb = o.val().BoundingBox(); m = max(bb.xlen, bb.ylen, bb.zlen)/2
    ax.set_xlim(-m, m); ax.set_ylim(-m, m); ax.set_zlim(0, 2*m); ax.view_init(25, -55)
    ax.set_title(f"{n} as printed ({bb.xlen:.0f} x {bb.ylen:.0f} x {bb.zlen:.0f} mm)"); ax.set_axis_off()
plt.tight_layout(); plt.savefig(sys.argv[1], dpi=100)
