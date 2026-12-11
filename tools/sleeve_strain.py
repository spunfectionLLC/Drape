# Run from the repo root: PYTHONPATH=. python tools/sleeve_strain.py long_sleeve_tee,hoodie jersey 3 male_M
"""'Snug on the arms' on male_M: the number behind it (p90 of strain / comfortable stretch on the arm, > 1 = red),
over repeated GPU drapes. usage: arms.py key[,key] fabric runs"""
import sys
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, "tests")
from test_v25_simple import _web_drape          # noqa: E402
from drape.studio import server as S             # noqa: E402
from drape.freeform import _surf                 # noqa: E402

keys = sys.argv[1].split(","); fab = sys.argv[2]; runs = int(sys.argv[3])
seen = []
orig = S._advise


def spy(body, x, vstrain, block, params, comfy=S.COMFORT_MIN, inside=0, lock=None):
    seen.append((body, np.array(x), np.array(vstrain), np.broadcast_to(np.asarray(comfy, float), np.shape(vstrain)).copy()))
    return orig(body, x, vstrain, block, params, comfy, inside, lock)


S._advise = spy
init = S.api_init()
a = S.api_avatar({"measurements": init["examples"][sys.argv[4] if len(sys.argv) > 4 else "male_M"]})
for key in keys:
    d = S.api_starter({"avatar": a["id"], "key": key})["design"]
    for r in range(runs):
        seen.clear()
        res, z = _web_drape(S, a["id"], d, fab)
        body, x, vs, comfy = seen[-1]
        hot = vs > S.SNUG_STRAIN
        Sf = _surf(body)
        near = cKDTree(Sf.V).query(x[hot])[1]
        on = Sf.regions["arm"][near] > 0.5
        idx = np.flatnonzero(hot)[on]
        if not len(idx):
            print(f"{key} {fab} run {r}: no snug points on the arms"); continue
        over = vs[idx] / comfy[idx]
        red = [m["text"] for m in res.get("advice", []) if m.get("level") == "problem"]
        print(f"{key} {fab} run {r}: arm share {on.sum() / hot.sum():.2f}, p50 {np.percentile(over, 50):.2f} "
              f"p90 {np.percentile(over, 90):.2f} p99 {np.percentile(over, 99):.2f}  n={len(idx)}  red={red}", flush=True)
        h = body.human
        names = [str(n) for n in z["panel_names"]]
        bad = np.flatnonzero(vs / comfy > 2)
        if len(bad) and len(z["panel_id"]) == len(x):
            from collections import Counter
            pc = Counter(names[i] for i in z["panel_id"][bad])
            past = []
            for i in bad:
                sd = min(("l", "r"), key=lambda q: np.linalg.norm(x[i] - h.joint(f"{q}-hand")))
                w, e = h.joint(f"{sd}-hand"), h.joint(f"{sd}-elbow")
                ax = (w - e) / np.linalg.norm(w - e)
                past.append((x[i] - w) @ ax * 100)
            print(f"    >2x: {len(bad)} pts, pieces {dict(pc)}, cm past the wrist p10/50/90 {np.round(np.percentile(past, [10, 50, 90]), 1)}", flush=True)

