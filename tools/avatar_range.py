"""How well the avatar reaches a range of bodies (CLAUDE.md "Bodies": every body is valid).

For each body: the fitted avatar's tape vs the numbers given (and what it chose for the ones left on
auto), fit time, and front + side renders in out/avatar_range/ to check the shape looks natural.
    python tools/avatar_range.py [WEIGHT_MAX MEASURE_MAX OVER_COST [nowiden]]
"folds" counts torso edges creased sharper than 45 degrees, per 1000 (the surface folding at the sliders' extremes).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

from drape import human
from drape.measurements import Measurements

OUT = Path("out/avatar_range")
OUT.mkdir(parents=True, exist_ok=True)
if len(sys.argv) >= 4:
    human.WEIGHT_MAX, human.MEASURE_MAX, human.OVER_COST = map(float, sys.argv[1:4])
    human.WIDEN = len(sys.argv) < 5 or sys.argv[4] != "nowiden"
tag = f"w{human.WEIGHT_MAX:g}_m{human.MEASURE_MAX:g}_c{human.OVER_COST:g}" + ("" if human.WIDEN else "_nowiden")

# only height, chest, waist, hips given (the rest on auto, as the studio sends them)
BODIES = {
    "female_M": dict(sex="female", height=166, chest=92, waist=74, hip=100),
    "female_plus": dict(sex="female", height=165, chest=125, waist=118, hip=135),
    "female_plus2": dict(sex="female", height=165, chest=140, waist=150, hip=160),
    "female_plus3": dict(sex="female", height=160, chest=160, waist=165, hip=180),
    "male_plus": dict(sex="male", height=180, chest=130, waist=130, hip=125),
    "male_plus2": dict(sex="male", height=178, chest=150, waist=160, hip=150),
    "female_slim": dict(sex="female", height=172, chest=80, waist=60, hip=86),
    "female_tyler_2026_11_28": dict(sex="female", height=152.4, chest=177.8, waist=165.1, hip=177.8),   # 60 / 70 / 65 / 70 in
}
AUTO = ("shoulder_width", "neck", "upper_arm", "arm_length", "thigh", "inseam")


def meas(d):
    m = Measurements(**{k: v for k, v in d.items()})
    for k in ("shoulder_width", "neck", "upper_arm", "arm_length"):   # auto: not a target
        setattr(m, k, None)
    return m


def render(h, path):
    """front, side and back, shaded (so folds and webbing show), triangles drawn back to front"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    V, T = h.verts, h.tris[(h.tris < len(h.verts)).all(1)]
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1), 1e-12)[:, None]
    fig, ax = plt.subplots(1, 3, figsize=(9, 6))
    for a, (i, j, k, sg), t in zip(ax, ((0, 1, 2, 1), (2, 1, 0, 1), (0, 1, 2, -1)), ("front", "side", "back")):
        view = np.zeros(3); view[k] = sg
        face = fn @ view
        vis = face > 0
        light = np.clip(fn[vis] @ (view * 0.8 + np.array([0.3, 0.5, 0.0])), 0, 1)
        P = V[T[vis]][:, :, [i, j]] * np.array([sg if k == 2 else 1, 1])
        order = np.argsort(V[T[vis]][:, :, k].mean(1) * sg)
        a.add_collection(PolyCollection(P[order], facecolors=plt.cm.Greys_r(0.15 + 0.75 * light[order]), edgecolors="none"))
        a.set_aspect("equal"); a.axis("off"); a.set_title(t)
        a.set_xlim(-0.55, 0.55); a.set_ylim(0, 2.0)
    fig.savefig(path, dpi=90, bbox_inches="tight"); plt.close(fig)


def folds(h):
    """torso edges where the surface creases sharper than 45 degrees (folds), per mille"""
    V, T = h.verts, h.tris[(h.tris < len(h.verts)).all(1)]
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1), 1e-12)[:, None]
    E = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1)
    f = np.tile(np.arange(len(T)), 3)
    o = np.lexsort((E[:, 1], E[:, 0]))
    E, f = E[o], f[o]
    same = (E[1:] == E[:-1]).all(1)
    a, b = f[:-1][same], f[1:][same]
    torso = h.regions["torso"][:len(V)][E[:-1][same]].min(1) > 0.5
    ang = np.degrees(np.arccos(np.clip((fn[a] * fn[b]).sum(1), -1, 1)))
    return 1000 * float((ang[torso] > 45).mean())


print(f"limits: weight <= {human.WEIGHT_MAX}, measure targets within +-{human.MEASURE_MAX}, cost past the sliders {human.OVER_COST}")
for name, d in BODIES.items():
    t = time.time()
    h, rows = human.fit_human(meas(d))
    R = {r["measurement"]: r for r in rows}
    given = "  ".join(f"{k} {R[k]['avatar_cm']:.0f}/{d[k]}" for k in ("chest", "waist", "hip"))
    auto = "  ".join(f"{k} {R[k]['avatar_cm']:.0f}" for k in AUTO)
    worst = max(abs(R[k]["avatar_cm"] - d[k]) for k in ("chest", "waist", "hip"))
    ext = " ".join(f"{k[4:]} {v * 100:.1f}" for k, v in h.fit["params"].items() if k.startswith("ext-") and v > 0)
    print(f"{name:13s} worst {worst:5.1f} cm | {given} | auto: {auto} | weight {h.fit['params']['weight']:.2f}"
          f"{' | growth cm ' + ext if ext else ''} | folds {folds(h):.1f}/1000 | {time.time() - t:.0f} s", flush=True)
    render(h, OUT / f"{name}_{tag}.png")
