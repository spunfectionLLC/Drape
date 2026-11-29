"""v1.7.2 (2026-11-28): bodies past MakeHuman's range (Tyler: 60 in tall, 70 / 65 / 70 in chest / waist / hips) grow
the whole torso smoothly, chest, waist and hips each to its number (v1.7.3: along its normals, human._extend); the
arms swing out from the shoulder until they clear it. Every body is valid (CLAUDE.md "Bodies")."""
import numpy as np
import pytest

from drape.human import N_BODY, fit_human
from drape.measurements import Measurements


def _fit(**kw):
    m = Measurements(**kw)
    for k in ("shoulder_width", "neck", "upper_arm", "arm_length"):      # on auto, as the studio sends them
        setattr(m, k, None)
    h, rows = fit_human(m)
    return h, {r["measurement"]: r for r in rows}


@pytest.fixture(scope="module")
def tyler():
    return _fit(sex="female", height=152.4, chest=177.8, waist=165.1, hip=177.8)


def test_chest_waist_and_hips_each_reach_their_number(tyler):
    h, R = tyler
    for k in ("height", "chest", "waist", "hip"):
        assert abs(R[k]["avatar_cm"] - R[k]["target_cm"]) < 1.0, (k, R[k])
    assert h.shape.widen and all(h.shape.widen["e"][k] > 0 for k in ("chest", "waist", "hip"))


def test_the_hanging_arms_clear_the_torso(tyler):
    h, _ = tyler
    V, reg = h.verts, {k: v[:N_BODY] for k, v in h.regions.items()}
    H = h.height()
    arm = (reg["arm"] + reg["hand"]) > 0.5
    core = (1 - reg["arm"] - reg["hand"] - reg["head"]) > 0.5
    from drape.meshmeasure import Tape
    armpit = Tape(h).lines()["armpit"]
    for side in (1, -1):
        on = np.sign(V[:, 0]) == side
        hang = on & arm & (V[:, 1] < armpit - 0.06 * H)
        torso = on & core
        bad = 0
        for p in V[hang][::7]:
            near = V[torso & (np.abs(V[:, 1] - p[1]) < 0.005 * H) & (np.abs(V[:, 2] - p[2]) < 0.02 * H)]
            if len(near) and side * p[0] < np.abs(near[:, 0]).max():
                bad += 1
        assert bad == 0, (side, bad)


def test_a_smooth_torso_no_ledge(tyler):
    """The old belly put the missing girth into a band at the waist: a ledge. Now the girth changes smoothly with height."""
    from drape.meshmeasure import Tape, horizontal_girth
    h, _ = tyler
    T = Tape(h)
    L = T.lines()
    ys = np.linspace(L["hip"], L["chest"], 40)
    g = np.array([horizontal_girth(h.verts, T.torso_legs, y) for y in ys])
    assert np.abs(np.diff(g)).max() < 0.05 * g.mean()          # no jump of more than 5 % between neighbouring tapes
