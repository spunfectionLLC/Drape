"""Realistic human avatar from the MakeHuman base mesh and shape targets
(CC0, via MPFB2; see data/MAKEHUMAN_LICENSE_CC0.md).

Shape = base mesh + weighted morph targets, combined the way MakeHuman does:
  macros   sex (0 = female .. 1 = male), muscle, weight (0..1, 0.5 = average),
           height (0..1), breast cup size and firmness (female), ethnicity mix
  measure  targets that change one measurement in an anatomically shaped way
           (bust, underbust, waist, hips, shoulders, neck, upper arm, thigh...),
           each in -1..1
These targets were sculpted by artists on real anatomy, so a body that gets
bigger gains it where people do (belly, hips, upper arms, under the chin),
instead of every girth swelling like a tube.

Mesh is in metres, y up, facing +z, standing in the A-pose the base mesh ships
in (arms ~35 deg from vertical).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA = Path(__file__).parent / "data" / "makehuman.npz"
N_BODY = 13380   # the 'body' group; vertices after it are helpers / joint cubes


@lru_cache(maxsize=1)
def _data():
    z = np.load(DATA)
    targets = {}
    for k in z.files:
        if k.startswith("t_idx/"):
            name = k[len("t_idx/"):]
            targets[name] = (z[k].astype(np.int64), z["t_d/" + name].astype(np.float64))
    joints = {k[len("joint/"):]: z[k] for k in z.files if k.startswith("joint/")}
    regions = {k[len("region/"):]: z[k].astype(np.float64) for k in z.files if k.startswith("region/")}
    return z["V"].astype(np.float64), z["tris"], targets, joints, regions


def _three(v):
    """MakeHuman's min/average/max interpolation for a 0..1 slider. Values
    past the ends extrapolate the end target (used sparingly by the fitter
    for bodies beyond MakeHuman's range, e.g. a 100+ cm male waist)."""
    if v < 0.5:
        return {"min": 1 - v / 0.5, "average": v / 0.5, "max": 0.0}
    return {"min": 0.0, "average": 1 - (v - 0.5) / 0.5, "max": (v - 0.5) / 0.5}


MEASURE_TARGETS = ["measure-bust-circ", "measure-underbust-circ", "measure-waist-circ", "measure-hips-circ",
                   "measure-shoulder-dist", "measure-napetowaist-dist", "measure-waisttohip-dist",
                   "measure-frontchest-dist", "measure-neck-circ", "measure-neck-height",
                   "measure-upperarm-circ", "measure-upperarm-length", "measure-lowerarm-length",
                   "measure-thigh-circ", "measure-calf-circ", "measure-upperleg-height",
                   "measure-lowerleg-height", "buttocks-volume", "stomach-pregnant"]


@dataclass
class Shape:
    sex: float = 0.0            # 0 female .. 1 male
    muscle: float = 0.5
    weight: float = 0.5
    height: float = 0.5         # MakeHuman height slider (proportions of tall/short people)
    cup: float = 0.5            # breast size (female)
    firmness: float = 0.5
    ethnicity: tuple = (1 / 3, 1 / 3, 1 / 3)   # african, asian, caucasian
    measure: dict = field(default_factory=dict)  # MEASURE_TARGETS name -> -1..1
    smooth_chest: bool = True   # dress-form style: flatten nipple detail (MakeHuman nipple targets)
    scale: float = 1.0          # uniform scale applied last (exact height)
    hand_scale: float = 1.0
    hand_width: float = 1.0     # across and through the hand (girth), about the hand's own axis
    foot_scale: float = 1.0
    widen: dict | None = None   # the torso past MakeHuman's range: see _extend (set by fit_human)
    wide_tape: bool = False     # measured the way bodies past MakeHuman's range are (meshmeasure.Tape.lines)


def build_vertices(s: Shape) -> np.ndarray:
    V0, _, T, _, regions = _data()
    V = V0.copy()

    def add(name, w):
        if abs(w) < 1e-9 or name not in T or len(T[name][0]) == 0:  # neutral targets are empty
            return
        i, d = T[name]
        V[i] += w * d

    sexes = {"female": 1 - s.sex, "male": s.sex}
    mus, wts = _three(s.muscle), _three(s.weight)
    for g, gw in sexes.items():
        if gw <= 0:
            continue
        for m, mw in mus.items():
            for w, ww in wts.items():
                base = gw * mw * ww
                if base <= 0:
                    continue
                add(f"universal-{g}-young-{m}muscle-{w}weight", base)
                if s.height < 0.5:
                    add(f"{g}-young-{m}muscle-{w}weight-minheight", base * (0.5 - s.height) * 2)
                elif s.height > 0.5:
                    add(f"{g}-young-{m}muscle-{w}weight-maxheight", base * (s.height - 0.5) * 2)
                if g == "female":
                    cups, firms = _three(s.cup), _three(s.firmness)
                    for c, cw in cups.items():
                        for f, fw in firms.items():
                            if c == "average" and f == "average":
                                continue
                            add(f"female-young-{m}muscle-{w}weight-{c}cup-{f}firmness", base * cw * fw)
        for race, rw in zip(("african", "asian", "caucasian"), s.ethnicity):
            add(f"{race}-{g}-young", gw * rw)
    if s.smooth_chest:
        add("nipple-point-decr", 1.0)
        add("nipple-size-decr", 1.0)
    for name, v in s.measure.items():
        if v < 0:
            add(f"{name}-decr", -v)
        elif v > 0:
            add(f"{name}-incr", v)

    # hands / feet: scale about wrist / ankle, blended by skin weight
    if abs(s.hand_scale - 1) > 1e-9 or abs(s.foot_scale - 1) > 1e-9 or abs(s.hand_width - 1) > 1e-9:
        V = _scale_extremities(V, s.hand_scale, s.foot_scale, regions, s.hand_width)
    # stand on the floor, centred, then scale to the exact height
    floor = V[:N_BODY, 1].min()
    V[:, 1] -= floor
    V[:, 0] -= V[:N_BODY, 0].mean()
    torso = regions["torso"] > 0.5
    V[:, 2] -= np.median(V[:N_BODY][torso, 2])   # garments wrap around the z = 0 axis
    if s.widen:
        V = _extend(V, s.widen, regions)
    return V * s.scale


# ------------------------------------------------------- past MakeHuman's range --
# v1.7.3 (2026-11-28): where MakeHuman's sliders run out, the torso grows along its own surface normals
# (a normal flow). How fast each point grows comes from MakeHuman's own sculpted targets: the normal
# component of the weight target (more at the front of the waist than the back, as bodies gain), plus
# the region's own sculpted shape (the belly at the waist, the seat at the hips). Three amplitudes, chest / waist / hip
# ("e", metres of growth where the profile is 1), are unknowns of the fit itself (fit_human), each
# applied over a smooth band of heights round its line. Each of EXT_STEPS steps moves points along the
# current normals, then smooths them along the surface only (an implicit Laplacian step with its normal
# part removed: no crowding into folds, no girth lost). The torso next to the arms grows less (the arm
# swings out instead), and the arms then swing out from the shoulder, through their skin weights,
# until the hanging arm clears the torso by ARM_CLEAR. Their joints follow (helper vertices).
EXT_STEPS = 8              # flow steps
EXT_SMOOTH = 3.0           # the tangential smoothing per step (implicit, lambda; measured: 0.3 left 82 folds per 1000, 3.0: 40)
EXT_DIFFUSE = 60           # smoothing passes on each body's growth field (C1-like across the torso's borders)
EXT_DIFFUSE_SPEED = 300    # ... on the speeds from the targets (about 10 cm: with 12 the bust, belly and seat ballooned apart)
EXT_FLOOR = 0.25           # every torso point grows at least this share of the region's typical speed
EXT_NEAR_ARM = 0.05        # torso within this share of height of the arm grows less (the arm swings out)
ARM_CLEAR = 0.010          # room between a hanging arm and the torso (share of height)
ARM_SWING_MAX = 35.0       # degrees: the most the arms swing out
EXT_REGIONS = ("chest", "waist", "hip")
# the region's own sculpted shape, added to the weight target's growth (measured: the bust's own target ballooned the
# breasts under the normal flow, so the chest grows as the weight target does)
_EXT_TARGETS = {"chest": (), "waist": ("stomach-pregnant-incr",), "hip": ("buttocks-volume-incr",)}


@lru_cache(maxsize=1)
def _mesh_ops():
    """The body mesh's umbrella operator W (row-normalised adjacency) and the implicit smoothing solve."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import splu
    tris = _data()[1]
    i = np.r_[tris[:, 0], tris[:, 1], tris[:, 2], tris[:, 1], tris[:, 2], tris[:, 0]]
    j = np.r_[tris[:, 1], tris[:, 2], tris[:, 0], tris[:, 0], tris[:, 1], tris[:, 2]]
    A = sp.coo_matrix((np.ones(len(i)), (i, j)), shape=(N_BODY, N_BODY)).tocsr()
    A.data[:] = 1.0
    W = sp.diags(1.0 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
    I = sp.identity(N_BODY, format="csr")
    lu = splu((I + EXT_SMOOTH * (I - W)).tocsc())
    F = sp.coo_matrix((np.ones(3 * len(tris)), (tris.T.ravel(), np.tile(np.arange(len(tris)), 3))),
                      shape=(N_BODY, len(tris))).tocsr()            # vertex <- its triangles
    return W.tocsr(), lu.solve, F


def _normals(B, tris):
    fn = np.cross(B[tris[:, 1]] - B[tris[:, 0]], B[tris[:, 2]] - B[tris[:, 0]])
    n = _mesh_ops()[2] @ fn if len(B) == N_BODY else None
    if n is None:
        n = np.zeros_like(B)
        for k in range(3):
            np.add.at(n, tris[:, k], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


@lru_cache(maxsize=1)
def _near_arm():
    """0 at the arms, rising smoothly (smoothstep) to 1 at EXT_NEAR_ARM of the height away from them (base mesh)."""
    from scipy.spatial import cKDTree
    V0, _, _, _, regions = _data()
    B = V0[:N_BODY]
    arm = (regions["arm"][:N_BODY] + regions["hand"][:N_BODY]) > 0.5
    d = np.clip(cKDTree(B[arm]).query(B)[0] / (EXT_NEAR_ARM * np.ptp(B[:, 1])), 0, 1)
    return d * d * (3 - 2 * d)


def _diffuse(f, n=None):
    W = _mesh_ops()[0]
    for _ in range(EXT_DIFFUSE if n is None else n):
        f = 0.5 * f + 0.5 * (W @ f)
    return f


@lru_cache(maxsize=4)
def _ext_speed(sex):
    """Per region, how fast each body point grows along its normal: the normal component of MakeHuman's weight
    target plus the region's own target (_EXT_TARGETS), on the base mesh, smoothed, floored, scaled so the region's typical
    (90th percentile) torso speed is 1."""
    V0, tris, T, _, regions = _data()
    B = V0[:N_BODY]
    n = _normals(B, tris)

    def dense(name):
        D = np.zeros_like(V0)
        if name in T and len(T[name][0]):
            D[T[name][0]] = T[name][1]
        return D[:N_BODY]
    Dw = sum(gw * (dense(f"universal-{g}-young-averagemuscle-maxweight") - dense(f"universal-{g}-young-averagemuscle-averageweight"))
             for g, gw in (("female", 1 - sex), ("male", sex)) if gw > 0)
    core = np.clip(1 - regions["arm"][:N_BODY] - regions["hand"][:N_BODY] - regions["head"][:N_BODY], 0, 1) > 0.5
    out = {}
    for r in EXT_REGIONS:
        D = Dw + sum(dense(t) for t in _EXT_TARGETS[r])
        a = _diffuse(np.clip((D * n).sum(1), 0.0, None), EXT_DIFFUSE_SPEED)
        typ = np.percentile(a[core & (a > 0)], 90) if (core & (a > 0)).any() else 1.0
        out[r] = np.maximum(a / typ, EXT_FLOOR)
    return out


def _ext_bands(y, L):
    """Per region, its share of the growth at each height (fractions of height): smooth (PCHIP, no overshoot),
    1 at its own line, falling to 0 at the neighbouring lines; the hip band reaches half way down to the crotch
    and fades out above the upper thigh, the chest band fades out above the armpits."""
    from scipy.interpolate import PchipInterpolator
    ks = [L["crotch"] - 0.07, L["crotch"], L["hip"], L["waist"], L["chest"], L["armpit"], L["armpit"] + 0.09]
    vals = {"hip": [0, 0.5, 1, 0, 0, 0, 0], "waist": [0, 0, 0, 1, 0, 0, 0], "chest": [0, 0, 0, 0, 1, 0.8, 0]}
    keep = [0]
    for i in range(1, len(ks)):
        if ks[i] > ks[keep[-1]] + 0.004:      # lines too close together: keep the first
            keep.append(i)
    xs = np.array([ks[i] for i in keep])
    out = {}
    for r, v in vals.items():
        f = PchipInterpolator(xs, [v[i] for i in keep])
        out[r] = np.where((y > xs[0]) & (y < xs[-1]), f(np.clip(y, xs[0], xs[-1])), 0.0)
    return out


def _extend(V, w, regions):
    """The torso grown by w["e"] (metres per region) round w["lines"] (fractions of the unscaled height),
    sex w["sex"]; then the arms swung clear. Returns new vertices (helpers follow their body vertices)."""
    e = {r: float(w.get("e", {}).get(r, 0.0)) for r in EXT_REGIONS}
    if not any(e.values()):
        return V
    V = V.copy()
    tris = _data()[1]
    B0 = V[:N_BODY].copy()
    B = B0.copy()
    H = B[:, 1].max()
    core = np.clip(1 - regions["arm"][:N_BODY] - regions["hand"][:N_BODY] - regions["head"][:N_BODY], 0, 1)
    arm = np.clip(regions["arm"][:N_BODY] + regions["hand"][:N_BODY], 0, 1)
    near_arm = _near_arm()
    bands = _ext_bands(B[:, 1] / H, w["lines"])
    speed0 = _ext_speed(round(float(w.get("sex", 0.0)), 3))
    speed = _diffuse(sum(e[r] * bands[r] * speed0[r] for r in EXT_REGIONS) * core * near_arm) * core   # metres in all
    act = np.clip(np.abs(speed) / max(np.abs(speed).max() * 0.15, 1e-9), 0, 1)   # where the surface smoothing acts
    solve = _mesh_ops()[1]
    for _ in range(EXT_STEPS):
        n = _normals(B, tris)
        B += (speed / EXT_STEPS)[:, None] * n
        S = np.stack([solve(B[:, k]) for k in range(3)], 1) - B
        S -= (S * n).sum(1)[:, None] * n                                      # along the surface only
        B += act[:, None] * S
    if w.get("swing", True):
        B = _swing_arms(B, V, arm, core, H)
    V[:N_BODY] = B
    V[N_BODY:] += (B - B0)[_helper_owner()]
    return V


def _swing_arms(B, V, arm, core, H):
    """Each arm swings out about its shoulder joint (in the front plane, weighted by the arm's skin weight) by the
    least angle (bisection, at most ARM_SWING_MAX) for which every hanging-arm point is ARM_CLEAR outside the torso
    (signed distance to the nearest torso point along its normal). The top of the arm next to the armpit is left out:
    it joins the torso on every body."""
    from scipy.spatial import cKDTree
    joints = _data()[3]
    tris = _data()[1]
    n = _normals(B, tris)
    for side in (1.0, -1.0):
        on = np.sign(B[:, 0]) == side
        tor = on & (core > 0.5)
        jn = next((k for k in ("r-shoulder", "l-shoulder") if side * V[joints[k]].mean(0)[0] > 0), None)
        if jn is None or not tor.any():
            continue
        ji = np.asarray(joints[jn])
        own = np.where(ji >= N_BODY, _helper_owner()[np.clip(ji - N_BODY, 0, None)], ji)
        J = (V[ji].mean(0) + (B - V[:N_BODY])[own].mean(0))[:2]
        hang = on & (arm > 0.5) & (np.hypot(B[:, 0] - J[0], B[:, 1] - J[1]) > 0.10 * H) & (B[:, 1] < J[1])
        if not hang.any():
            continue
        tree, TP, TN = cKDTree(B[tor]), B[tor], n[tor]

        def rot(P, th):
            c, s_ = np.cos(side * th), np.sin(side * th)
            q = P[:, :2] - J
            return np.stack([J[0] + c * q[:, 0] - s_ * q[:, 1], J[1] + s_ * q[:, 0] + c * q[:, 1]], 1)

        def clear(th):
            P = B[hang].copy()
            P[:, :2] = rot(P, th)
            k = tree.query(P)[1]
            return bool(np.all(((P - TP[k]) * TN[k]).sum(1) > ARM_CLEAR * H))
        if clear(0.0):
            continue
        lo, hi = 0.0, np.radians(ARM_SWING_MAX)
        if clear(hi):
            for _ in range(8):
                mid = 0.5 * (lo + hi)
                lo, hi = (lo, mid) if clear(mid) else (mid, hi)
        th = hi
        B = B.copy()
        R = rot(B[on], th)
        B[on, :2] += arm[on, None] * (R - B[on, :2])
    return B


@lru_cache(maxsize=1)
def _helper_owner():
    """Each helper vertex (joint cubes, after N_BODY) follows its nearest body vertex."""
    from scipy.spatial import cKDTree
    V0 = _data()[0]
    return cKDTree(V0[:N_BODY]).query(V0[N_BODY:])[1]


def _scale_extremities(V, hs, fs, regions, hw=1.0):
    V = V.copy()
    j = lambda n: V[_data()[3][n]].mean(0)
    for side in ("l", "r"):
        for reg, joint, sc in (("hand", f"{side}-hand", hs), ("foot", f"{side}-ankle", fs)):
            wide = hw if reg == "hand" else 1.0
            if abs(sc - 1) < 1e-9 and abs(wide - 1) < 1e-9:
                continue
            c = j(joint)
            w = regions[reg].copy()
            # this side only
            sel = np.sign(V[:N_BODY, 0] - V[:N_BODY, 0].mean()) == np.sign(c[0])
            w[~sel] = 0
            Vb = V[:N_BODY]
            if abs(wide - 1) > 1e-9:      # girth: scale across the hand's own axis, length unchanged
                ax = np.mean([j(f"{side}-finger-{k}-1") for k in (2, 3, 4, 5)], axis=0) - c
                ax /= np.linalg.norm(ax)
                r = Vb - c
                perp = r - np.outer(r @ ax, ax)
                Vb += (w[:, None] * (wide - 1)) * perp
            Vb += (w[:, None] * (sc - 1)) * (Vb - c)
    return V


class Human:
    """A shaped, scaled MakeHuman body: mesh + joints + regions."""

    def __init__(self, shape: Shape):
        self.shape = shape
        self.V = build_vertices(shape)
        V0, tris, _, joints, regions = _data()
        self.tris = tris
        self._joints = joints
        self.regions = regions

    @property
    def verts(self):
        return self.V[:N_BODY]

    def joint(self, name: str) -> np.ndarray:
        return self.V[self._joints[name]].mean(0)

    def height(self) -> float:
        return float(self.verts[:, 1].max() - self.verts[:, 1].min())

    def region_tris(self, *names, thresh=0.5):
        w = sum(self.regions[n] for n in names)
        ok = w[self.tris].min(1) > thresh
        return self.tris[ok]


# ----------------------------------------------------------------- fitting --
FIT_MAP = {   # measurement -> MakeHuman measure target that moves it
    "chest": "measure-bust-circ",
    "underbust": "measure-underbust-circ",
    "waist": "measure-waist-circ",
    "hip": "measure-hips-circ",
    "shoulder_width": "measure-shoulder-dist",
    "neck": "measure-neck-circ",
    "upper_arm": "measure-upperarm-circ",
    "thigh": "measure-thigh-circ",
}


def _height_slider(sex, target_h, muscle, weight):
    hs = np.array([0.0, 0.5, 1.0])
    H = [Human(Shape(sex=sex, muscle=muscle, weight=weight, height=v)).height() for v in hs]
    return float(np.clip(np.interp(target_h, H, hs), 0.0, 1.0))


# How far the fitter's sliders may go and what going past their usual range costs. Past them the torso grows
# along its normals (_extend), with the growth's amplitudes as unknowns of the same fit, instead of stretching
# the sliders' sculpted shapes further (that extrapolation crowded the surface into folds). Every body is valid
# (CLAUDE.md "Bodies").
WEIGHT_MAX = 1.3           # MakeHuman's weight macro, a little past its slider as its usual fits always were
MEASURE_MAX = 1.5          # the local measure targets, and the belly and seat shapes
OVER_COST = 0.05           # per unit past a slider's own range
EXTRA_SHAPES = True        # MakeHuman's belly and seat shapes, for bodies past the sliders
WIDEN = True               # grow the torso past the sliders (_extend)
WIDER_FROM_CM = 2.5        # ... only when a girth is this short with the sliders alone (their fits are within 1.5)
EXT_MAX = 0.3              # m: the most growth per region
EXT_MIN = -0.06            # m: a region may give back a little of what its neighbours' growth spread onto it
EXT_COST = 0.2             # the cost of 5 cm of growth in the joint solve: the sliders go first
EXT_POLISH_COST = 0.002    # ... and in the last solve (growth alone): small, so no girth is held short
FIT_TOL_CM = 0.25          # every exact tape within this of its target: done
FIT_ROUNDS = 6             # re-anchorings of the smooth tapes (bodyfit.Probe) per pass
FIT_NFEV = 40              # solver steps per anchoring
FIT_WEIGHT = {"inseam": 4.0}   # the inseam sets trouser length: with every girth also given it lost the trade-off

_TAPE = {"chest": "chest", "waist": "waist", "hip": "hip", "shoulder_width": "shoulder_width", "neck": "neck",
         "upper_arm": "upper_arm", "arm_length": "arm_length", "underbust": "underbust", "thigh": "thigh",
         "inseam": "crotch_height"}


def fit_human(m, reg=0.03, verbose=False):
    """Fit a Human to a Measurements (cm). Returns (human, report rows).

    Unknowns: body weight (MakeHuman's 'weight' macro: whole-body, anatomically distributed), one measure target
    per given girth or width, arm and leg length if given, and, only for bodies past the sliders, MakeHuman's belly
    and seat shapes and the torso's growth (_extend). The measure targets carry a small penalty (reg) so body
    weight explains as much as it can first, the way real bodies differ. Height is in every residual (each
    measurement is read at the scale that makes the body exactly H tall). The tapes inside the solver are smooth
    (bodyfit.Probe, with exact gradients); the fit re-anchors them on the exact tapes until those read the targets."""
    from scipy.optimize import least_squares
    from .bodyfit import Probe
    from .meshmeasure import Tape

    sex = 1.0 if str(getattr(m, "sex", "male")).lower().startswith("m") else 0.0
    muscle = getattr(m, "muscle", None)
    muscle = 0.5 if muscle is None else float(muscle)
    H = m.height / 100.0
    hslider = _height_slider(sex, H, muscle, 0.5)

    wanted = {k: getattr(m, k) for k in ("chest", "waist", "hip", "shoulder_width", "neck", "upper_arm",
                                         "arm_length", "underbust", "thigh", "inseam")
              if getattr(m, k, None) is not None}
    mkeys = [k for k in wanted if k in FIT_MAP]
    # sculpted shapes for the belly and seat: how larger bodies gain at the waist and hips (forward and round,
    # not as a tube)
    extra = [n for n, k in (("stomach-pregnant", "waist"), ("buttocks-volume", "hip")) if EXTRA_SHAPES and k in wanted]
    gk = [k for k in EXT_REGIONS if k in wanted] if WIDEN else []
    names = (["weight"] + [FIT_MAP[k] for k in mkeys] + extra + (["arm"] if "arm_length" in wanted else [])
             + (["leg"] if "inseam" in wanted else []) + [f"ext-{k}" for k in gk])
    i_extra = {n: 1 + len(mkeys) + j for j, n in enumerate(extra)}
    i_arm = names.index("arm") if "arm" in names else None
    i_leg = names.index("leg") if "leg" in names else None
    i_ext = {k: names.index(f"ext-{k}") for k in gk}
    n = len(names)
    state = {"lines": None}         # the lines the torso grows round, once past the sliders

    def shape_from(x, swing=True, ext=True):
        meas = {FIT_MAP[k]: x[1 + i] for i, k in enumerate(mkeys)}
        meas.update({nm: x[i] for nm, i in i_extra.items()})
        if i_arm is not None:
            meas["measure-upperarm-length"] = meas["measure-lowerarm-length"] = x[i_arm]
        if i_leg is not None:       # inseam: thigh and shin lengthen together
            meas["measure-upperleg-height"] = meas["measure-lowerleg-height"] = x[i_leg]
        e = {k: float(x[i]) for k, i in i_ext.items()}
        grow = ext and state["lines"] is not None and any(e.values())
        return Shape(sex=sex, muscle=muscle, weight=x[0], height=hslider, measure=meas,
                     cup=getattr(m, "cup", None) or 0.5,
                     widen=dict(lines=state["lines"], e=e, sex=sex, swing=swing) if grow else None,
                     wide_tape=state["lines"] is not None)

    def human(x):
        s = shape_from(x)
        h = Human(s)
        s.scale = H / h.height()
        h.V = h.V * s.scale          # the same as building at that scale (the scale is applied last)
        return h

    drop = {}                   # the armpit's drop below the shoulder joint (share of height), measured once a pass

    def exact(h):
        """the tailor's tapes (the armpit from its drop, as the old fit did: its search takes seconds)"""
        if "rel" not in drop:
            T0 = Tape(h)
            drop["rel"] = (h.joint(f"{T0.side}-shoulder")[1] - T0.armpit_y()) / h.height()
        T = Tape(h, fast=True, armpit_drop=drop["rel"] * h.height())
        return T, {k: getattr(T, _TAPE[k])() * 100 for k in wanted}

    # the penalty rows: local sliders (reg), past a slider's range (OVER_COST), growth (EXT_COST); one unknown each
    regs = np.full(n, reg)
    regs[0] = 0.0
    if i_leg is not None:
        regs[i_leg] = reg * 0.15     # leg length is a length, not something body weight explains
    is_ext = np.zeros(n, bool)
    is_ext[list(i_ext.values())] = True
    regs[is_ext] = EXT_COST / 0.05
    cost_ext = {"c": EXT_COST}

    def pen(x, free):
        r, d = [], []
        for i in free:
            c = cost_ext["c"] / 0.05 if is_ext[i] else regs[i]
            if c:
                r.append(c * x[i]); d.append((i, c))
            if not is_ext[i]:
                past = (x[0] - 1.0) if i == 0 else abs(x[i]) - 1.0
                r.append(OVER_COST * max(0.0, past))
                d.append((i, OVER_COST * (past > 0) * (1.0 if i == 0 else np.sign(x[i]))))
        return np.array(r), d

    def solve(x, free, lo, hi, probe, bias):
        free = list(free)
        xr = x.copy()
        # the growth, linear about this anchor (re-anchoring rebuilds it from the flow): the slider body plus the
        # growth here plus its slope per metre times the change in each amplitude
        ex = [i for i in free if is_ext[i]]
        if ex and state["lines"] is not None:
            Vns = build_vertices(shape_from(xr, ext=False))
            Vg = build_vertices(shape_from(xr, swing=False))
            G0 = Vg - Vns
            dG = {}
            for i in ex:
                eps = 1e-3 if xr[i] + 1e-3 <= hi[i] else -1e-3
                xe = xr.copy(); xe[i] += eps
                dG[i] = (build_vertices(shape_from(xe, swing=False)) - Vg) / eps
        else:
            G0, dG = 0.0, {}

        def body(xc):
            V = build_vertices(shape_from(xc, ext=False))
            return V + G0 + sum((xc[i] - xr[i]) * g for i, g in dG.items()) if dG else V

        def unpack(xf):
            xc = xr.copy(); xc[free] = xf
            return xc

        def meas_rows(val):
            top = val["top"]
            return np.array([(100 * H * val[k] / top + bias[k] - t) / t * FIT_WEIGHT.get(k, 1.0) for k, t in wanted.items()])

        def F(xf):
            xc = unpack(xf)
            return np.r_[meas_rows(probe.values(body(xc))), pen(xc, free)[0]]

        def J(xf):
            xc = unpack(xf)
            V0 = build_vertices(shape_from(xc, ext=False))
            V = V0 + G0 + sum((xc[i] - xr[i]) * g for i, g in dG.items()) if dG else V0
            dVs = []
            for i in free:          # the body is piecewise linear in the sliders: a small step is its exact slope
                if is_ext[i]:
                    dVs.append(dG.get(i, np.zeros_like(V)))
                    continue
                eps = 1e-4 if xc[i] + 1e-4 <= hi[i] else -1e-4
                xe = xc.copy(); xe[i] += eps
                dVs.append((build_vertices(shape_from(xe, ext=False)) - V0) / eps)
            val, jac = probe.values_jac(V, dVs)
            top, dtop = val["top"], jac["top"]
            Jm = np.array([100 * H * (jac[k] * top - val[k] * dtop) / top ** 2 / t * FIT_WEIGHT.get(k, 1.0)
                           for k, t in wanted.items()])
            _, d = pen(xc, free)
            Jp = np.zeros((len(d), len(free)))
            for row, (i, g) in enumerate(d):
                Jp[row, free.index(i)] = g
            return np.vstack([Jm, Jp])
        r = least_squares(F, np.clip(x[free], lo[free], hi[free]), jac=J, bounds=(lo[free], hi[free]), method="trf",
                          x_scale="jac", max_nfev=FIT_NFEV, verbose=2 if verbose else 0)
        return unpack(r.x), r

    def run(x, free, lo, hi):
        """solve on the smooth tapes, re-anchored on the exact ones; the best body by its exact tapes"""
        best, sol, last, prev, sec = None, None, None, None, False
        for rnd in range(FIT_ROUNDS + 1):
            h = human(x)
            T, ex = exact(h)
            err = {k: ex[k] - t for k, t in wanted.items()}
            worst = max((abs(v) for v in err.values()), default=0.0)
            if best is None or worst < best[0] - 1e-6:
                best = (worst, x.copy(), h, T, err)
            if verbose:
                print(f"round {rnd}: worst {worst:.2f} cm", {k: round(v, 2) for k, v in err.items()})
            if worst < FIT_TOL_CM or rnd == FIT_ROUNDS or (last is not None and np.allclose(x, last, atol=1e-5)):
                break                     # done, or the solver can't move (at the sliders' limits)
            last = x.copy()
            # a tape that flips from over to under between rounds (its cross-section's outline changed: a belly
            # reaching the hip line): the next body is the secant point between the two, not another solve
            kw = max(err, key=lambda k: abs(err[k])) if err else None
            if prev is not None and not sec and kw and prev[1][kw] * err[kw] < 0:
                xp, ep, ec = prev[0], prev[1][kw], err[kw]
                prev, sec = (x.copy(), err), True
                x = np.clip(xp + ep / (ep - ec) * (x - xp), lo, hi)
                continue
            sec = False
            prev = (x.copy(), err)
            probe = Probe(h, T, wanted)
            val = probe.values(build_vertices(shape_from(x, swing=False)))      # = the solve's body at the anchor
            bias = {k: ex[k] - 100 * H * val[k] / val["top"] for k in wanted}
            x, sol = solve(x, free, lo, hi, probe, bias)
        return best, sol

    def bounds(ext):
        lo = np.r_[0.0, -MEASURE_MAX * np.ones(n - 1)]
        hi = np.r_[WEIGHT_MAX, MEASURE_MAX * np.ones(n - 1)]
        for i in i_extra.values():        # a belly or seat shape only adds (its negative isn't sculpted)
            lo[i] = 0.0
        for i in i_ext.values():
            lo[i], hi[i] = (EXT_MIN, EXT_MAX) if ext else (0.0, 0.0)
        return lo, hi

    # first the sliders alone (no belly or seat shape, no growth): a body MakeHuman reaches is fitted by its own
    # shapes; then, only if a girth is still short, the belly and seat shapes and the torso's growth join in
    x0 = np.r_[0.5, np.zeros(n - 1)]
    free = [i for i in range(n) if i not in i_extra.values() and not is_ext[i]]
    lo, hi = bounds(False)
    best, sol = run(x0, free, lo, hi)
    short = max((-best[4][k] for k in ("chest", "waist", "hip", "underbust", "thigh", "upper_arm", "neck",
                                       "shoulder_width") if k in wanted), default=0.0)
    if short > WIDER_FROM_CM and (i_extra or i_ext):
        h1, T1 = best[2], best[3]
        state["lines"] = {k: v / h1.height() for k, v in T1.lines().items()}
        drop.clear()                      # the grown torso: measure its armpit once more
        lo, hi = bounds(True)
        x1 = best[1].copy()
        for k, i in i_ext.items():        # a start for the growth: a share of what's missing there
            x1[i] = float(np.clip(max(0.0, -best[4][k]) / 100 / (2 * np.pi) * 0.5, 0.0, EXT_MAX))
        # (growth that's negative shrinks a region along its normals: _extend takes any sign)
        best, sol2 = run(x1, list(range(n)), lo, hi)
        # then the growth alone, nearly free, until the girths read their numbers (the sliders stay as found)
        cost_ext["c"] = EXT_POLISH_COST
        best3, sol3 = run(best[1].copy(), list(i_ext.values()), lo, hi)
        if max(abs(v) for v in best3[4].values()) <= max(abs(v) for v in best[4].values()):
            best = best3
        sol = sol3 or sol2 or sol
    xs, h = best[1], best[2]
    s = h.shape
    # hands and feet: scale about wrist / ankle if measured
    T = Tape(h)
    if getattr(m, "hand_length", None):
        s.hand_scale = m.hand_length / (T.hand_length() * 100)
    if getattr(m, "foot_length", None):
        s.foot_scale = m.foot_length / (T.foot_length() * 100)
    if s.hand_scale != 1 or s.foot_scale != 1:
        h = Human(s)
        s.scale *= H / h.height()
        h = Human(s)
    if getattr(m, "hand_girth", None):       # around the knuckles: widen/narrow the hand to it
        for _ in range(2):
            s.hand_width *= m.hand_girth / (Tape(h).hand_girth() * 100)
            h = Human(s)
    T = Tape(h)
    got = T.all()
    rows = []
    for k in ("height", "chest", "underbust", "waist", "hip", "shoulder_width", "neck", "upper_arm",
              "arm_length", "thigh", "inseam", "hand_length", "hand_girth", "foot_length"):
        want = getattr(m, k, None)
        rows.append({"measurement": k, "target_cm": want, "avatar_cm": round(got[k], 2),
                     "error_cm": None if want is None else round(got[k] - want, 2)})
    h.fit = dict(params=dict(zip(names, np.round(xs, 3))), height_slider=hslider, sex=sex,
                 cost=float(sol.cost) if sol is not None else 0.0, nfev=int(sol.nfev) if sol is not None else 0)
    return h, rows
