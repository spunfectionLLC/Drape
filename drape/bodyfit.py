"""Smooth tapes for the avatar fit (v1.7.3, 2026-11-28; human.fit_human).

The tailor's tapes in meshmeasure.Tape find their lines by search ("the fullest girth near the bust") and cut the
mesh there: exact, but their value jumps whenever the search picks another slice, which stalls a least-squares
solver. Inside the fit each tape is instead a fixed set of points embedded in the mesh: a point on a mesh edge
(two vertices and a fraction), a vertex, or a joint (the mean of its helper vertices). They're taken from the exact
tape on the current body (the convex hull of its cross-section for a girth, its path for a length), so the probe's
points are a sparse linear map of the vertices, Q = A V, and each measurement is a smooth function of Q:

  loop      the perimeter of the closed polygon (a girth: the tape bridges hollows, as the hull did)
  path      the length of the open polyline (shoulder width, arm length)
  softmin   a soft minimum of the points' heights (the crotch, for the inseam; tau = SOFT_TAU)
  top       the height of the crown point

Their exact gradients are written out (`grad`), so with dV/dx the solver gets an exact Jacobian. The fitter
re-anchors: it measures the body with the exact tapes, rebuilds the probe there, and carries the difference
between the two as a fixed offset, until the exact tapes read the targets.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.spatial import ConvexHull

from .human import N_BODY

SOFT_TAU = 0.003        # m: the crotch's soft minimum


def _slice_emb(V, tris, p0, n):
    """Where the plane (p0, n) cuts the triangles' edges: points (k,3) and their embedding (ia, ib, t)."""
    d = (V - p0) @ n
    out_p, out_a, out_b, out_t = [], [], [], []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        ia, ib = tris[:, a], tris[:, b]
        da, db = d[ia], d[ib]
        x = (da * db) < 0
        if not x.any():
            continue
        t = da[x] / (da[x] - db[x])
        out_p.append(V[ia[x]] + t[:, None] * (V[ib[x]] - V[ia[x]]))
        out_a.append(ia[x]); out_b.append(ib[x]); out_t.append(t)
    if not out_p:
        return np.zeros((0, 3)), np.zeros(0, int), np.zeros(0, int), np.zeros(0)
    return np.concatenate(out_p), np.concatenate(out_a), np.concatenate(out_b), np.concatenate(out_t)


class Probe:
    """Smooth stand-ins for the tapes of one body. Build with `Probe(h, T, keys)` (h a Human, T its exact Tape),
    evaluate on any vertex array of the same mesh (unscaled is fine: every measurement but the soft minimum scales
    with the body)."""

    def __init__(self, h, T, keys):
        self.rows, self.cols, self.vals = [], [], []
        self.nq = 0
        self.items = {}                     # key -> (kind, slice of Q rows)
        V = h.V
        add = self._add
        for k in list(keys) + ["top"]:
            fn = getattr(self, f"_m_{k}", None)
            if fn is not None:
                fn(h, T, V, add)
        self.A = sp.csr_matrix((self.vals, (self.rows, self.cols)), shape=(self.nq, len(V)))

    # ------------------------------------------------------------ embedding
    def _add(self, key, kind, pts):
        """pts: list of [(vertex, weight), ...] per point."""
        start = self.nq
        for p in pts:
            for vi, w in p:
                self.rows.append(self.nq); self.cols.append(int(vi)); self.vals.append(float(w))
            self.nq += 1
        self.items[key] = (kind, slice(start, self.nq))

    @staticmethod
    def _edges(ia, ib, t):
        return [[(a, 1 - tt), (b, tt)] for a, b, tt in zip(ia, ib, t)]

    @staticmethod
    def _hull2(P2):
        if len(P2) < 4:
            return np.zeros(0, int)
        return ConvexHull(P2).vertices          # counter-clockwise order

    def _horiz_loop(self, key, V, tris, y, add, near=None, radius=None):
        P, ia, ib, t = _slice_emb(V, tris, np.array([0, y, 0.0]), np.array([0, 1.0, 0]))
        if near is not None:
            ok = np.linalg.norm(P[:, [0, 2]] - near, axis=1) < radius
            P, ia, ib, t = P[ok], ia[ok], ib[ok], t[ok]
        hv = self._hull2(P[:, [0, 2]])
        if len(hv):
            add(key, "loop", self._edges(ia[hv], ib[hv], t[hv]))

    def _limb_loop(self, key, h, T, V, tris, ja, jb, fracs, radius, add):
        a, b = h.joint(f"{T.side}-{ja}"), h.joint(f"{T.side}-{jb}")
        n = (b - a) / np.linalg.norm(b - a)
        u = np.cross(n, [0, 0, 1.0]); u /= np.linalg.norm(u); v = np.cross(n, u)
        best = None
        for f in fracs:
            c = a + (b - a) * f
            P, ia, ib, t = _slice_emb(V, tris, c, n)
            ok = np.linalg.norm(P - c, axis=1) < radius
            if ok.sum() < 4:
                continue
            P2 = np.stack([(P[ok] - c) @ u, (P[ok] - c) @ v], 1)
            H = ConvexHull(P2)
            if best is None or H.area > best[0]:
                best = (H.area, ia[ok][H.vertices], ib[ok][H.vertices], t[ok][H.vertices])
        if best is not None:
            add(key, "loop", self._edges(*best[1:]))

    # ---------------------------------------------------------- measurements
    def _m_chest(self, h, T, V, add):
        self._horiz_loop("chest", V, T.torso, T.lines()["chest"], add)

    def _m_underbust(self, h, T, V, add):
        self._horiz_loop("underbust", V, T.torso, T.lines()["underbust"], add)

    def _m_waist(self, h, T, V, add):
        self._horiz_loop("waist", V, T.torso, T.lines()["waist"], add)

    def _m_hip(self, h, T, V, add):
        self._horiz_loop("hip", V, T.torso_legs, T.lines()["hip"], add)

    def _m_neck(self, h, T, V, add):
        nb = h.joint("neck")
        self._horiz_loop("neck", V, h.region_tris("torso", "head", thresh=0.3), nb[1] + 0.025 * h.height() / 1.7, add,
                         near=nb[[0, 2]], radius=0.10)

    def _m_upper_arm(self, h, T, V, add):
        self._limb_loop("upper_arm", h, T, V, T.arms, "shoulder", "elbow", np.linspace(0.3, 0.6, 7), 0.09, add)

    def _m_thigh(self, h, T, V, add):
        tris, r = T.thigh_cut()
        self._limb_loop("thigh", h, T, V, tris, "upper-leg", "knee", np.linspace(0.12, 0.3, 7), r, add)

    @staticmethod
    def _vertex_at(V, p):
        return int(np.argmin(np.linalg.norm(V[:N_BODY] - p, axis=1)))

    def _m_shoulder_width(self, h, T, V, add):
        P = T.shoulder_path()                    # tip, down 1.5 cm, across the back (hull), down, tip
        ends = [self._vertex_at(V, P[0]), self._vertex_at(V, P[-1])]
        y = P[1, 1]
        S, ia, ib, t = _slice_emb(V[:N_BODY], h.tris, np.array([0, y, 0.0]), np.array([0, 1.0, 0]))
        xa, xb = sorted((P[0, 0], P[-1, 0]))
        ok = (S[:, 0] > xa) & (S[:, 0] < xb)
        S, ia, ib, t = S[ok], ia[ok], ib[ok], t[ok]
        hv = self._hull2(S[:, [0, 2]])
        if not len(hv):
            return
        back = hv[S[hv, 2] <= S[hv, 2].mean()]
        back = back[np.argsort(S[back, 0])]
        if P[0, 0] > P[-1, 0]:
            back = back[::-1]
        add("shoulder_width", "path", [[(ends[0], 1.0)]] + self._edges(ia[back], ib[back], t[back]) + [[(ends[1], 1.0)]])

    def _m_arm_length(self, h, T, V, add):
        P = T.arm_path()                         # shoulder tip, outside of the elbow, outside of the wrist: vertices
        add("arm_length", "path", [[(self._vertex_at(V, p), 1.0)] for p in P])

    def _m_inseam(self, h, T, V, add):
        B = V[:N_BODY]
        sel = np.flatnonzero((np.abs(B[:, 0]) < 0.02) & (B[:, 1] < h.joint("pelvis")[1]))
        if len(sel):
            add("inseam", "softmin", [[(i, 1.0)] for i in sel])

    def _m_top(self, h, T, V, add):
        add("top", "top", [[(int(np.argmax(V[:N_BODY, 1])), 1.0)]])

    # ------------------------------------------------------------ values
    def points(self, V):
        return self.A @ V

    @staticmethod
    def _value_grad(kind, Q):
        """value of one measurement and d value / d Q (same shape as Q)."""
        G = np.zeros_like(Q)
        if kind in ("loop", "path"):
            R = np.roll(Q, -1, 0) - Q if kind == "loop" else np.diff(Q, axis=0)
            ln = np.linalg.norm(R, axis=1)
            U = R / np.maximum(ln, 1e-12)[:, None]
            if kind == "loop":
                G += np.roll(U, 1, 0) - U          # point j: +u_{j-1} (end of segment j-1), -u_j (start of j)
            else:
                G[1:] += U; G[:-1] -= U
            return float(ln.sum()), G
        if kind == "softmin":
            y = Q[:, 1]
            m = y.min()
            w = np.exp(-(y - m) / SOFT_TAU)
            G[:, 1] = w / w.sum()
            return float(m - SOFT_TAU * np.log(w.sum())), G
        G[0, 1] = 1.0                            # top
        return float(Q[0, 1]), G

    def values(self, V):
        Q = self.points(V)
        return {k: self._value_grad(kind, Q[sl])[0] for k, (kind, sl) in self.items.items()}

    def values_jac(self, V, dVs):
        """values, and d value / d x_j for each dV_j = dV/dx_j (list of vertex arrays)."""
        Q = self.points(V)
        val, jac = {}, {}
        dQs = [self.A @ d for d in dVs]
        for k, (kind, sl) in self.items.items():
            v, G = self._value_grad(kind, Q[sl])
            val[k] = v
            jac[k] = np.array([float((G * dQ[sl]).sum()) for dQ in dQs])
        return val, jac
