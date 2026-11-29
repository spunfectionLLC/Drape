# Technical disclosure: fitting a blendshape body to tape measurements with smooth embedded tapes and normal-flow growth past the shape space

**Published by:** Spunfection LLC (Spunfection Studio™, https://spunfection.studio)
**Date of first publication:** 2026-11-28
**Status:** public technical disclosure, released so that anyone may use these methods. The open-source code is published under the project's licence (`drape/human.py`, `drape/bodyfit.py`, `drape/meshmeasure.py`, `tools/avatar_range.py`, `tests/test_v39_bodyfit.py`; release v1.7.3).

---

## 1. Summary

This document describes how a 3D body is built from a person's tape measurements (height, chest, waist, hips, and optionally more), so that garments can be drafted and draped on it. The method:

1. **Starts from a hand-authored blendshape body**: a base mesh plus artist-sculpted morph targets ("sliders"), combined piecewise-linearly, with a skeleton whose joints are averages of helper vertices.
2. **Fits the sliders by bounded least squares** to the measurements, with the measurements read by **smooth tapes**: fixed point sets embedded in the mesh, so each measurement is a smooth function of the vertices with an exact gradient.
3. **Re-anchors** the smooth tapes on exact tailor's tapes (plane cuts, convex hulls, landmark searches) and carries the difference as a fixed offset, until the exact tapes read the targets.
4. **Puts the height inside every residual**: every measurement is read at the uniform scale that makes the body exactly the person's height.
5. **Grows the torso past the shape space** when the sliders run out, by a **normal flow** whose per-point speed comes from the normal component of the artist's own sculpted targets, with surface-only smoothing at each step. The growth's amplitudes, one per body region, are unknowns of the same fit.
6. **Swings the arms clear** of the grown torso by the least shoulder rotation, applied through the arms' skin weights, with the skeleton re-derived from the shaped mesh.

No learned model is used and no data of any real person: the fit is a direct, bounded solve from the person's own numbers each time.

## 2. The body model

- **Base mesh and targets.** A CC0 human base mesh (about 13,400 body vertices plus helper vertices for the joints) and its morph targets: whole-body "macro" targets (sex, muscle, weight, height, breast size and firmness, ethnicity mix) and local "measure" targets (bust, underbust, waist, hips, shoulder distance, neck, upper arm, thigh, arm and leg lengths…), plus sculpted belly and seat shapes.
- **Combination.** Each macro slider in 0..1 blends its min / average / max targets with MakeHuman-style piecewise-linear weights; the macro targets multiply across sex × muscle × weight (and height, breast size and firmness for those combinations). Each measure slider in −1..1 applies its "decrease" or "increase" target linearly. The body is therefore **piecewise linear in every slider**.
- **Placement.** The body is stood on the floor, centred left to right, and the torso centred on the vertical axis garments wrap round; then scaled uniformly (section 5).
- **Joints.** Each joint is the mean of a fixed set of helper vertices. Helper vertices that a deformation outside the targets would leave behind follow their nearest body vertex, so the skeleton always follows the shaped mesh.

## 3. Exact tapes (the reference)

The exact tapes read the mesh as a tailor would:
- **Girths** (chest, underbust, waist, hips, neck): the perimeter of the convex hull of a horizontal cross-section (a tape bridges hollows such as the cleavage or between the buttocks), limited to the torso by skin-weight regions (arms down). The hip cut includes the legs.
- **Lines** found from the girth profile between the crotch and the armpit: the waist as the narrowest girth near its place on the spine, the chest as the fullest girth (within 5 % of height below the armpits on larger bodies), the hips where the seat protrudes furthest at the back, the underbust as the narrowest just under the chest. The armpit is found by walking down from the shoulder joint until there's air between the arm and the side; inside the fit its drop below the shoulder joint is measured once per pass and reused.
- **Limb girths** (upper arm, thigh): the largest convex-hull perimeter of cuts perpendicular to the bone over a range of positions along it.
- **Lengths**: shoulder width along the back's hull from shoulder tip to shoulder tip; arm length over the outside of the elbow to the wrist; the inseam as the lowest torso point between the legs; height from the floor to the crown.

These searches are exact but **not smooth**: their value jumps whenever the search picks another slice or another hull vertex, which stalls a least-squares solver that estimates slopes from them.

## 4. Smooth embedded tapes

For the solver, each tape is replaced by a fixed set of points **embedded in the mesh**, taken from the exact tape on the current body:
- a point on a mesh edge where the exact cut crossed it, stored as (vertex a, vertex b, fraction t): p = (1 − t)·V[a] + t·V[b];
- a mesh vertex (the shoulder tips, the outside of the elbow and wrist, the crotch candidates, the crown);
- (optionally) a joint, as the mean of its helper vertices.

For a girth, the embedded points are the **convex-hull vertices** of the exact cut, in hull order. All points together are a sparse linear map of the vertices, **Q = A·V**. Each measurement is a smooth function of its rows of Q:

| Kind | Value | Gradient with respect to its points |
|---|---|---|
| loop (girths) | Σ‖Q[j+1] − Q[j]‖ round the closed polygon | point j: u(j−1) − u(j), u the unit segment directions |
| path (shoulder width, arm length) | the same along an open polyline | ends get one term, inner points two |
| soft minimum (crotch height) | m − τ·log Σ exp(−(y_i − m)/τ), m = min y, τ = 3 mm | softmax weights on the heights |
| top (crown) | the crown vertex's height | 1 on its height |

Because the embedded points move with the mesh, the line heights move smoothly with the body's shape too. The slope of the body with respect to each slider, dV/dx, is exact from a small step, because the body is piecewise linear in the sliders (the step is taken towards the interior of the bounds). With dQ = A·dV and the gradients above, the solver gets an **exact Jacobian** of every measurement.

**Re-anchoring.** Each round:
1. builds the body at the current sliders and reads it with the exact tapes;
2. stops if every exact tape is within 0.25 cm of its target (or the sliders can't move, or the round limit is reached);
3. rebuilds the embedded tapes from the exact tapes on this body;
4. sets each measurement's **offset** = exact − smooth at this body, so smooth + offset equals exact here;
5. solves the least-squares problem (section 6) on smooth + offset.

**Secant step.** When the worst tape flips sign between two rounds (its cut's hull changed between anchorings, for example a growing belly reaching the hip line), the next body is the secant point between the two rounds' sliders for that tape, x = x_prev + e_prev / (e_prev − e_now) · (x_now − x_prev), instead of another solve.

The reported values are always the exact tapes.

## 5. Height inside every residual

Every girth and length is homogeneous of degree 1 in a uniform scale, and the floor is at height 0. So each measurement is read as

  M_k(x) = 100 · H · m_k(V(x)) / top(V(x))  [cm],

where H is the person's height in metres, m_k the smooth tape on the unscaled body, and top the crown's height. Its gradient follows by the quotient rule. The solver therefore knows that lengthening the legs or growing the torso changes the scale that every other measurement is read at; there is no "scale to height afterwards" step that undoes the girth fit.

## 6. The solve

Unknowns: body weight (the whole-body macro, anatomically distributed by its sculpted targets); one local measure target per girth or width given; arm and leg length if given; for bodies past the sliders, the sculpted belly and seat shapes and the growth amplitudes (section 7). The residuals are, per measurement, w_k · (M_k + offset_k − target_k) / target_k, with w_k = 1 except w = 4 for the inseam (a length that sets trouser length, which otherwise loses the trade-off against many given girths), plus:
- a small penalty on each local slider (0.03 per unit; 0.0045 on the leg length), so that body weight explains as much as it can first;
- a cost for going past each slider's normal range (0.05 per unit past it);
- a cost on each growth amplitude (below).

Bounded trust-region least squares (trust-region reflective, Jacobian-scaled variables), at most 40 evaluations per anchoring.

**Passes.**
1. **Sliders alone** (weight up to 1.3, local targets within ±1.5; no belly, seat or growth). A body the shape space reaches is fitted by its own sculpted shapes, and nothing else changes it.
2. **Only if a girth is still short by more than 2.5 cm:** the belly and seat shapes (0..1.5) and the growth join. The lines the growth is placed round are taken from the pass-1 body and held. First a joint solve with an **expensive** growth cost (0.2 per 5 cm) so that the sliders and sculpted shapes are used first, then a **polish** with only the growth free and a tiny cost (0.002 per 5 cm), so no girth is held short of its number by the penalty.

**Linearised growth per anchoring.** The growth is a flow (section 7), costly to evaluate. Inside each solve, the body is modelled as V(x) = V_sliders(x) + G(x_a) + Σ_r (e_r − e_r,a)·∂G/∂e_r, about the anchor x_a: the exact slider body plus the anchor's growth plus its slope per metre of each amplitude (one small step each). Every re-anchoring rebuilds G and its slopes from the true flow, so the outer loop corrects the linearisation.

## 7. Growth past the shape space: a normal flow driven by the sculpted targets

When the sliders are exhausted, the torso grows along its own surface normals.

**Regions and bands.** Three regions, chest, waist and hip, each with a signed amplitude e_r (metres of growth where its profile is 1; from −0.06 m to 0.3 m). Each region applies over a band of heights built with a monotone piecewise-cubic (PCHIP) interpolation through knots at the body's own lines (fractions of height):

| Height | Hip band | Waist band | Chest band |
|---|---|---|---|
| 7 % of height below the crotch | 0 | 0 | 0 |
| crotch | 0.5 | 0 | 0 |
| hip line | 1 | 0 | 0 |
| waist line | 0 | 1 | 0 |
| chest line | 0 | 0 | 1 |
| armpits | 0 | 0 | 0.8 |
| 9 % of height above the armpits | 0 | 0 | 0 |

Knots closer than 0.4 % of height to the previous one are dropped. A negative amplitude lets a region give back what a neighbour's growth spread onto it.

**Speed from the sculpted targets.** For each region, the per-vertex speed on the base mesh is the **normal component** of the whole-body weight target's displacement (maximum weight minus average weight, blended by sex), plus the region's own sculpted shape (the belly target for the waist, the seat target for the hips; none for the chest, because the bust's own target concentrated the growth on the breasts, which a normal flow then inflated like spheres). Negative components are set to zero; the field is smoothed by 300 passes of an umbrella (uniform-weight Laplacian) average, about 10 cm along the surface; divided by its 90th percentile over the torso; and floored at 0.25, so every torso point grows a little. The front-to-back distribution of growth therefore **comes from the artist's targets** (on the base mesh, the weight target's normal growth at the waist is about three times larger at the front than at the back, and about even round the hips) rather than from fixed factors.

**The growth field.** Speed = Σ_r e_r · band_r(y) · speed_r, times the torso mask (one minus the arm, hand and head skin weights), times a falloff near the arms (smoothstep of the distance to the nearest arm vertex over 5 % of height, on the base mesh), smoothed by 60 umbrella passes and masked by the torso again.

**The flow.** Eight steps. Each step:
1. moves every point by speed/8 along the current vertex normals (area-weighted face normals);
2. smooths the surface: solves (I + λ(I − W))·V′ = V with λ = 3 (one sparse LU factorisation, reused), keeps only the part of V′ − V **along the surface** (its normal component removed, so no girth is lost), and applies it where the growth acts (in proportion to the local speed, full from 15 % of the largest).

Without the surface-only smoothing the flow crowded points into folds (82 sharp creases per 1000 torso edges on the largest test body, against 40 with it).

**Joints.** Helper vertices move with their nearest body vertex, so the joints, and anything placed on the skeleton (sleeves), follow the grown body.

## 8. The arms swing clear

The torso next to the arms grows less (the falloff above). Then, for each arm:
- the hanging arm is its points with arm skin weight over 0.5, below the shoulder joint and more than 10 % of height from it (the top of the arm next to the armpit joins the torso on every body);
- **clearance** is the signed distance of each hanging-arm point to the nearest grown-torso point, along that point's normal; the arm is clear when every point is at least 1 % of height outside;
- the least rotation about the shoulder joint, in the body's front plane, that clears it is found by bisection (eight halvings) up to 35°;
- the rotation is applied through the arm's skin weights (each point moves by its arm weight times the rigid rotation's displacement), so the shoulder blends, and the joints follow by their helper vertices.

## 9. Tapes on a grown body

On a grown body the waist and hip tapes stay on the lines from before the growth (a belly has no narrow point to find, and the seat's furthest-back point climbs into it). The thigh tape keeps to its own leg by side, with a 30 cm reach, because a grown thigh reaches past the usual 14 cm (bodies in the shape space are measured exactly as before).

## 10. Results

Eight test bodies, with height, chest, waist and hips given and everything else on auto (`python tools/avatar_range.py`). "Worst" is the largest miss of chest, waist and hips; "folds" counts torso edges creased sharper than 45° per 1000.

| Body (cm) | Worst miss | Fit time | Folds (previous method) |
|---|---|---|---|
| female 166 / 92 / 74 / 100 | 0.1 | 3 s (was 22 s) | 12.4 (12.4) |
| female 172 / 80 / 60 / 86 | 0.2 | 2 s (11 s) | 10.9 (10.9) |
| female 165 / 125 / 118 / 135 | 0.1 | 13 s (30 s) | 14.8 (17.5) |
| female 165 / 140 / 150 / 160 | 0.4 | 13 s (31 s) | 16.3 (32.7) |
| female 160 / 160 / 165 / 180 | 0.9 | 10 s (28 s) | 36.4 (36.6) |
| male 180 / 130 / 130 / 125 | 0.0 | 10 s (26 s) | 18.4 (19.5) |
| male 178 / 150 / 160 / 150 | 0.2 | 11 s (37 s) | 29.1 (39.6) |
| female 152.4 / 177.8 / 165.1 / 177.8 | 0.1 | 11 s (27 s) | 60.4 (43.6) |

The previous method stretched the sliders further (weight to 1.6, local targets to ±3) and then scaled each horizontal slice about its centre with fixed front / side / back factors, blended in height; it left horizontal creases and a ledge at the waist on the larger bodies. The new method's remaining creases on the largest body are fine surface detail on the chest, not a ledge.

## 11. Variants disclosed here

Each of the following is a variant of the method above, disclosed so it may be used freely:
- **Tapes:** geodesic or surface-following tapes instead of convex-hull polygons; any subset of hull or cut points; a soft maximum / minimum over several candidate heights for "fullest" and "narrowest" (τ annealed over rounds); smooth stand-ins for any other measurement (rise, back length, armhole depth, crotch length, hand and foot sizes); exact gradients from automatic differentiation instead of written out; any rule for when to re-anchor (a threshold on smooth − exact, every round, on a hull change).
- **Height:** the scale inside the residuals with a penalty on it; height sliders preferred over scale; any other single measurement (e.g. a fixed inseam) as the scaling reference.
- **Growth:** more regions (thighs, upper arms, calves, neck, back, bust as its own region), or regions from skin weights or from distances on the surface; amplitude fields in cylindrical coordinates (height × angle) with radial-basis or B-spline bases; speeds from any sculpted target or blend of targets (including a body's own current slider mix), or from statistics of synthetic bodies; any smoothing of the speeds (cotangent Laplacian, heat diffusion, bi-Laplacian); surface-only smoothing by any operator (implicit or explicit Laplacian, as-rigid-as-possible, mean-curvature flow), or a bi-Laplacian penalty on the displacement in the objective; more or fewer flow steps; signed or unsigned amplitudes; the flow solved jointly with the sliders (with exact slopes) instead of linearised per anchoring; growth applied to the legs, and the legs abducted for thigh clearance in the same way as the arms.
- **Arms:** clearance from any signed distance (grid, mesh, winding number), with or without fabric thickness added; rotation about several joints (clavicle elevation as well as shoulder abduction); applied by linear-blend or dual-quaternion skinning; solved by bisection, golden section or as a constraint in the fit.
- **Solve:** Levenberg–Marquardt or Gauss–Newton instead of trust-region reflective; sliders re-parameterised smoothly (e.g. through a sigmoid) instead of bounds; any staging of the passes or a single continuous pass with the growth's cost graded.
- **Bodies:** any blendshape body model (artist-authored or statistical), any mesh resolution, children and adults; running in a web browser (WebAssembly Python, WebGPU) or on a server.
- **Uses:** drafting sewing patterns to the fitted body, grading patterns across sizes, draping simulated garments on it, fit checking, and exporting the body for 3D printing or dress forms.

## 12. Data

No measurements, scans or photographs of real people are used, stored or shipped. The base mesh and its targets are CC0. The test bodies are sets of numbers chosen to span sizes.
