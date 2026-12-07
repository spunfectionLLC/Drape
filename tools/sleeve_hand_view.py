# Run from the repo root: PYTHONPATH=. python tools/sleeve_hand_view.py zip_jacket male_M out/hand.png
"""Where the sleeve and cuff start and end round the right hand. usage: handview.py key avatar out.png"""
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, "tests")
from test_v25_simple import _web_drape          # noqa: E402
from drape.studio import server as S             # noqa: E402

key, av, out = sys.argv[1], sys.argv[2], sys.argv[3]
seen = []
orig = S._advise
S._advise = lambda body, *a, **k: (seen.append(body), orig(body, *a, **k))[1]
init = S.api_init()
a = S.api_avatar({"measurements": init["examples"][av]})
d = S.api_starter({"avatar": a["id"], "key": key})["design"]
res, z = _web_drape(S, a["id"], d, "jersey")
body = seen[-1]; h = body.human
names = [str(n) for n in z["panel_names"]]
w, e = h.joint("r-hand"), h.joint("r-elbow")
fig, axs = plt.subplots(1, 2, figsize=(12, 8))
BV = h.V[:13380]
for ax, X, pid, title in ((axs[0], z["x0"], z["panel_id0"], "placed (start)"), (axs[1], z["x"], z["panel_id"], "draped (end)")):
    near_b = np.linalg.norm(BV - w, axis=1) < 0.22
    ax.scatter(BV[near_b, 0], BV[near_b, 1], s=1, c="0.8")
    near = np.linalg.norm(X - w, axis=1) < 0.22
    for j, n in enumerate(names):
        sel = near & (pid == j)
        if sel.any():
            ax.scatter(X[sel, 0], X[sel, 1], s=3, label=n)
    ax.axhline(w[1], c="k", lw=0.5); ax.text(w[0] + 0.07, w[1], "wrist joint")
    ax.axhline(e[1], c="k", lw=0.5, ls=":"); ax.set_aspect("equal"); ax.set_title(f"{key} {av}: {title}"); ax.legend(fontsize=7)
plt.savefig(out, dpi=90, bbox_inches="tight")
print("advice", [m["text"] for m in res.get("advice", [])])
print("sleeve_r hem y vs wrist (cm):", round((z["x"][z["panel_id"] == names.index("sleeve_r")][:, 1].min() - w[1]) * 100, 1))

# the overstretched points: where round the arm (angle) and along it, and how far from the sleeve's underarm seam
seen2 = []
x = z["x"]; pid = z["panel_id"]
from drape.studio.server import vertex_comfort  # noqa
import inspect
fit = z["fit"] if "fit" in z.files else None
E = z["edges"]; R = z["edge_rest"]
L = np.linalg.norm(x[E[:, 0]] - x[E[:, 1]], axis=1)
st = L / R - 1
vmax = np.zeros(len(x)); np.maximum.at(vmax, E[:, 0], st); np.maximum.at(vmax, E[:, 1], st)
ax_ = (w - e) / np.linalg.norm(w - e)
u = np.cross(ax_, [0, 0, 1.0]); u /= np.linalg.norm(u); v = np.cross(ax_, u)
for n in ("sleeve_l", "sleeve_r", "cuff", "cuff_2"):
    if n not in names:
        continue
    sel = np.flatnonzero((pid == names.index(n)) & (np.linalg.norm(x - w, axis=1) < 0.2))
    if not len(sel):
        continue
    bad = sel[vmax[sel] > 0.30]
    r = x[bad] - w
    ang = np.degrees(np.arctan2(r @ v, r @ u)).round()
    print(n, len(sel), "near this wrist;", len(bad), "edges over 30% at: along (cm)", np.round(r @ ax_ * 100, 1).tolist()[:25])
    print("   angle round the arm (deg)", ang.tolist()[:25])

from scipy.spatial import ConvexHull
def girth(P, c):
    r = P - c
    Q = np.stack([r @ u, r @ v], 1)
    return ConvexHull(Q).area * 100 if len(Q) > 4 else float("nan")
sl = (pid == names.index("sleeve_l")) | (pid == names.index("cuff_2"))
BV2 = BV[np.linalg.norm(BV - w, axis=1) < 0.25]
print(" along cm | arm girth | sleeve+cuff girth | sleeve rest girth?")
for t in range(-14, 9, 2):
    c = w + ax_ * t / 100
    bb = BV2[np.abs((BV2 - c) @ ax_) < 0.006]
    cc = x[sl & (np.abs((x - c) @ ax_) < 0.006) & (np.linalg.norm(x - c, axis=1) < 0.12)]
    print(f" {t:+4d}     | {girth(bb, c):6.1f}    | {girth(cc, c):6.1f}")
