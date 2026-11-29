"""v1.7.3 (2026-11-28): the avatar fit on smooth tapes (drape/bodyfit.py) with the height in every residual, and the
torso past MakeHuman's sliders grown along its normals (human._extend), its amplitudes unknowns of the fit.
Every body is valid (CLAUDE.md "Bodies")."""
import numpy as np
import pytest

from drape.bodyfit import Probe
from drape.human import Human, Shape, build_vertices, fit_human, EXT_REGIONS
from drape.measurements import Measurements
from drape.meshmeasure import Tape


def _m(**kw):
    m = Measurements(**kw)
    for k in ("shoulder_width", "neck", "upper_arm", "arm_length"):      # on auto, as the studio sends them
        setattr(m, k, None)
    return m


KEYS = ("chest", "waist", "hip", "underbust", "neck", "upper_arm", "thigh", "shoulder_width", "arm_length", "inseam")


@pytest.fixture(scope="module")
def body():
    s = Shape(weight=0.8, measure={"measure-waist-circ": 0.4})
    h = Human(s)
    return s, h, Tape(h)


def test_smooth_tapes_read_like_the_exact_ones(body):
    _, h, T = body
    P = Probe(h, T, KEYS).values(h.V)
    exact = {"chest": T.chest(), "waist": T.waist(), "hip": T.hip(), "underbust": T.underbust(), "neck": T.neck(),
             "upper_arm": T.upper_arm(), "thigh": T.thigh()}
    for k, v in exact.items():            # the same hull, embedded in the mesh: the same girth
        assert abs(P[k] - v) < 0.002, (k, P[k], v)
    assert abs(P["top"] - h.height()) < 1e-9


def test_smooth_tapes_have_exact_gradients(body):
    s, h, T = body
    probe = Probe(h, T, KEYS)
    rng = np.random.default_rng(1)
    dV = rng.normal(size=h.V.shape) * 1e-3
    v0, jac = probe.values_jac(h.V, [dV])
    eps = 1e-4
    vp, vm = probe.values(h.V + eps * dV), probe.values(h.V - eps * dV)
    for k in v0:
        fd = (vp[k] - vm[k]) / (2 * eps)
        assert abs(jac[k][0] - fd) < 1e-6 + 1e-4 * abs(fd), (k, jac[k][0], fd)


def test_no_growth_changes_nothing_and_growth_is_smooth_and_outward(body):
    s, h, T = body
    L = {k: v / h.height() for k, v in T.lines().items()}
    V0 = build_vertices(s)
    s2 = Shape(**{**s.__dict__, "widen": dict(lines=L, e={r: 0.0 for r in EXT_REGIONS}, sex=0.0)})
    assert np.array_equal(build_vertices(s2), V0)
    g = []
    for e in (0.01, 0.02, 0.03):
        s2.widen = dict(lines=L, e={r: e for r in EXT_REGIONS}, sex=0.0)
        h2 = Human(s2)
        s2.scale = 1.0
        T2 = Tape(h2)
        g.append([T2.chest(), T2.waist(), T2.hip()])
    g = np.array(g)
    assert (np.diff(g, axis=0) > 0).all()                       # more growth, bigger girths
    d2 = np.diff(g, 2, axis=0)
    assert np.abs(d2).max() < 0.25 * np.abs(np.diff(g, axis=0)).max()   # nearly linear in the amplitude


def test_bodies_in_makehumans_range_use_no_growth_and_fit_closely():
    h, rows = fit_human(_m(sex="female", height=166, chest=92, waist=74, hip=100))
    assert not h.shape.widen
    for r in rows:
        if r["target_cm"] is not None:
            assert abs(r["error_cm"]) < 0.3, r


def test_same_numbers_same_body():
    m = dict(sex="male", height=180, chest=104, waist=90, hip=102)
    a, _ = fit_human(_m(**m))
    b, _ = fit_human(_m(**m))
    assert np.array_equal(a.V, b.V)


def test_a_bigger_waist_grows_the_waist():
    base = dict(sex="female", height=165, chest=96, waist=80, hip=104)
    _, r0 = fit_human(_m(**base))
    _, r1 = fit_human(_m(**{**base, "waist": 82}))
    R0, R1 = ({r["measurement"]: r["avatar_cm"] for r in R} for R in (r0, r1))
    assert abs((R1["waist"] - R0["waist"]) - 2.0) < 0.3
    for k in ("chest", "hip", "height"):
        assert abs(R1[k] - R0[k]) < 0.5, k
