"""v1.7.5 (2026-12-06): long sleeves start wrapped round the forearm, and a cuffed sleeve ends at the wrist.

A long sleeve was wrapped round the arm at one radius (the upper arm's). The narrow lower sleeve then covered only
about half a circle, and the straight line between its underarm edges, which sewing pulls along, ran through the
forearm (1.5 mm from its axis): a seam point ended 13 mm inside the arm and stretched its neighbours 100-400%
("Snug on the arms" on the long-sleeve tee and hoodie). And the starters sewed a 6-7 cm cuff below a sleeve that
already reached the wrist, so the cuff sat on the hand."""
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def male_m():
    from drape.human import fit_human
    from drape.measurements import Measurements
    from drape.meshbody import MeshBody
    m = Measurements.load(ROOT / "measurements" / "male_M.json")
    h, _ = fit_human(m)
    return MeshBody(h, measurements=m), m


def test_the_underarm_seam_starts_clear_of_the_forearm(male_m):
    """At every height of a placed long sleeve, the line between its two underarm edges stays outside the body."""
    from drape.blocks import draft_block
    body, m = male_m
    g, _ = draft_block("long_sleeve", body, m, {})
    for name in ("sleeve_r", "sleeve_l"):
        j = g.panel_names.index(name)
        sel = np.flatnonzero(g.panel_id == j)
        X, U = g.x[sel], g.uv[sel]
        worst = np.inf
        for y in np.arange(0.01, 0.30, 0.01):           # the lower sleeve: hem to above the elbow
            row = np.abs(U[:, 1] - y) < 0.006
            if row.sum() < 4:
                continue
            a, b = X[row][np.argmin(U[row, 0])], X[row][np.argmax(U[row, 0])]
            seg = a + np.linspace(0.1, 0.9, 25)[:, None] * (b - a)
            worst = min(worst, float(body.sdf(seg).min()))
        assert worst > 0, (name, worst)


def test_placement_without_a_width_is_unchanged():
    from drape.garments import arm_wrap
    f0 = arm_wrap([0.18, 1.42, 0], [0.36, 1.18, 0], 0.08, 0.6, wrist=[0.45, 0.95, 0])
    f1 = arm_wrap([0.18, 1.42, 0], [0.36, 1.18, 0], 0.08, 0.6, wrist=[0.45, 0.95, 0], width=lambda v: 1.0)
    uv = np.array([[0.05, 0.1], [-0.1, 0.3], [0.0, 0.55]])
    assert np.allclose(f0(uv), f1(uv))                   # wide enough everywhere: the old radius


def test_a_cuff_comes_off_the_sleeve(male_m):
    from drape import features
    from drape.blocks import BLOCKS, body_measures
    from drape.starters import STARTERS
    if not features.on("OPENING_BANDS"):
        pytest.skip("bands off: no cuffs")
    body, m = male_m
    bm = body_measures(body, m)
    base = BLOCKS["long_sleeve"].defaults(bm)["sleeve_length"]
    for key, cuff in (("long_sleeve_tee", 6), ("hoodie", 7), ("cardigan", 7), ("zip_jacket", 7), ("button_up", 6)):
        d = STARTERS[key].build(body, m, bm)
        sl = next(p for p in d["pieces"] if p["name"] == "sleeve_r")
        assert sl["place"]["template"]["params"]["sleeve_length"] == pytest.approx(base - cuff, abs=0.05), key
