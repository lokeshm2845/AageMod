"""Road geometry from an OpenStreetMap centreline.

The core idea is simple and old: a curve of radius R can only be driven safely
up to the speed where the sideways (centripetal) demand stays within what the
tyre friction plus the road's banking can supply. Indian Roads Congress
standards (IRC:73, IRC:38, IRC:52) design curves with

    V^2 / (127 R) = e + f          (V in km/h, R in metres)

where e is superelevation (banking) and f is the side-friction factor. We run
that equation backwards: measure R from the map, and get the speed the curve
can safely carry.

The hard part is measuring R from a map that was traced by volunteers. Here we
use the discrete curvature at each OSM vertex: the turning angle at the vertex
divided by the length of road that vertex represents. When the volunteer put
vertices along the arc (most OSM curves) this gives R accurately; when vertices
are 100 m apart on a tight hairpin it cannot, and tests/test_geometry.py
measures exactly how badly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

EARTH_R = 6_371_000.0


# ---------------------------------------------------------------- projection
def project(lat: np.ndarray, lon: np.ndarray, lat0: float, lon0: float):
    """Equirectangular projection to metres around (lat0, lon0). Error is well
    under 0.1 % over a 100 km corridor, far below the map's own error."""
    x = np.radians(lon - lon0) * EARTH_R * math.cos(math.radians(lat0))
    y = np.radians(lat - lat0) * EARTH_R
    return x, y


def unproject(x: np.ndarray, y: np.ndarray, lat0: float, lon0: float):
    lat = np.degrees(y / EARTH_R) + lat0
    lon = np.degrees(x / (EARTH_R * math.cos(math.radians(lat0)))) + lon0
    return lat, lon


# ------------------------------------------------------------- way chaining
@dataclass
class Centreline:
    lat: np.ndarray
    lon: np.ndarray
    node_ids: list[int]
    x: np.ndarray = field(default=None)
    y: np.ndarray = field(default=None)
    s: np.ndarray = field(default=None)          # chainage of each vertex, m
    vertex_tags: list[dict] = field(default_factory=list)
    lat0: float = 0.0
    lon0: float = 0.0

    @property
    def length_m(self) -> float:
        return float(self.s[-1])


def chain_ways(ways: list[dict]) -> Centreline:
    """Join OSM way pieces of one road into a single ordered centreline.

    OSM splits a highway into many ways (at bridges, tag changes, edits). We
    start from the longest piece and keep extending both ends with the longest
    unused piece that shares the end node, which follows the main line and
    ignores short spurs and slip roads.
    """
    pieces = []
    for w in ways:
        if "geometry" not in w or len(w["nodes"]) < 2:
            continue
        pieces.append({
            "id": w["id"],
            "nodes": list(w["nodes"]),
            "coords": [(p["lat"], p["lon"]) for p in w["geometry"]],
            "tags": w.get("tags", {}),
        })
    if not pieces:
        raise ValueError("no usable ways for this road in the bounding box")

    def plen(p):
        c = p["coords"]
        return sum(_hav(c[i], c[i + 1]) for i in range(len(c) - 1))

    for p in pieces:
        p["len"] = plen(p)
    pieces.sort(key=lambda p: -p["len"])
    used = {pieces[0]["id"]}
    nodes = list(pieces[0]["nodes"])
    coords = list(pieces[0]["coords"])
    tags = [pieces[0]["tags"]] * len(nodes)

    def extend(at_end: bool) -> bool:
        end_node = nodes[-1] if at_end else nodes[0]
        cands = []
        for p in pieces:
            if p["id"] in used:
                continue
            if p["nodes"][0] == end_node:
                cands.append((p, False))
            elif p["nodes"][-1] == end_node:
                cands.append((p, True))
        if not cands:
            return False
        p, rev = max(cands, key=lambda c: c[0]["len"])
        used.add(p["id"])
        pn, pc = list(p["nodes"]), list(p["coords"])
        if rev:
            pn.reverse(); pc.reverse()
        if at_end:
            nodes.extend(pn[1:]); coords.extend(pc[1:]); tags.extend([p["tags"]] * (len(pn) - 1))
        else:
            pn.reverse(); pc.reverse()
            nodes[:0] = pn[:-1]; coords[:0] = pc[:-1]; tags[:0] = [p["tags"]] * (len(pn) - 1)
        return True

    while extend(True):
        pass
    while extend(False):
        pass

    lat = np.array([c[0] for c in coords])
    lon = np.array([c[1] for c in coords])
    cl = Centreline(lat=lat, lon=lon, node_ids=nodes, vertex_tags=tags)
    _finish(cl)
    return cl


def clip_to_bbox(cl: Centreline, bbox) -> Centreline:
    s, w, n, e = bbox
    inside = (cl.lat >= s) & (cl.lat <= n) & (cl.lon >= w) & (cl.lon <= e)
    # keep the longest contiguous run inside the box
    best, cur, best_rng = 0, 0, (0, 0)
    start = 0
    for i, ok in enumerate(inside):
        if ok:
            if cur == 0:
                start = i
            cur += 1
            if cur > best:
                best, best_rng = cur, (start, i + 1)
        else:
            cur = 0
    a, b = best_rng
    out = Centreline(lat=cl.lat[a:b], lon=cl.lon[a:b], node_ids=cl.node_ids[a:b],
                     vertex_tags=cl.vertex_tags[a:b])
    _finish(out)
    return out


def orient(cl: Centreline, start_north: bool = True) -> Centreline:
    """Make chainage run north to south (or the reverse) so reports read the
    same way every time."""
    if (cl.lat[0] < cl.lat[-1]) == start_north:
        out = Centreline(lat=cl.lat[::-1].copy(), lon=cl.lon[::-1].copy(),
                         node_ids=cl.node_ids[::-1], vertex_tags=cl.vertex_tags[::-1])
        _finish(out)
        return out
    return cl


def _finish(cl: Centreline):
    cl.lat0 = float(np.mean(cl.lat))
    cl.lon0 = float(np.mean(cl.lon))
    cl.x, cl.y = project(cl.lat, cl.lon, cl.lat0, cl.lon0)
    seg = np.hypot(np.diff(cl.x), np.diff(cl.y))
    cl.s = np.concatenate([[0.0], np.cumsum(seg)])


def _hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(h))


# --------------------------------------------------------------- curvature
def dedupe(x, y, min_gap: float = 1.0):
    """Drop vertices closer than min_gap metres to the previous kept vertex
    (duplicate nodes give undefined turning angles)."""
    keep = [0]
    for i in range(1, len(x)):
        if math.hypot(x[i] - x[keep[-1]], y[i] - y[keep[-1]]) >= min_gap:
            keep.append(i)
    return np.array(keep)


def simplify(x: np.ndarray, y: np.ndarray, tol_m: float) -> np.ndarray:
    """Douglas-Peucker: indices of vertices to keep so that no dropped vertex
    lies more than tol_m from the simplified line.

    Why: mappers' vertices wobble by a metre or two. On a densely traced road
    that wobble turns into large fake turning angles. Simplifying with a
    tolerance of about the wobble removes it, and it does so adaptively: on a
    sweeping curve the kept vertices end up far apart, on a hairpin close
    together (chord ~ sqrt(8 R tol))."""
    n = len(x)
    if n < 3 or tol_m <= 0:
        return np.arange(n)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ax, ay, bx, by = x[a], y[a], x[b], y[b]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        px, py = x[a + 1:b], y[a + 1:b]
        if L == 0:
            d = np.hypot(px - ax, py - ay)
        else:
            d = np.abs(dy * (px - ax) - dx * (py - ay)) / L
        k = int(np.argmax(d))
        if d[k] > tol_m:
            m = a + 1 + k
            keep[m] = True
            stack.append((a, m))
            stack.append((m, b))
    return np.nonzero(keep)[0]


def vertex_curvature(x: np.ndarray, y: np.ndarray):
    """Signed turning angle (rad, + = left) and represented length (m) at each
    interior vertex of a polyline. Endpoints get angle 0."""
    n = len(x)
    phi = np.zeros(n)
    rep = np.zeros(n)
    dx, dy = np.diff(x), np.diff(y)
    seg = np.hypot(dx, dy)
    hdg = np.arctan2(dy, dx)
    turn = np.diff(hdg)
    turn = (turn + np.pi) % (2 * np.pi) - np.pi
    phi[1:-1] = turn
    # The turn at a vertex is spread over the road around it. We use the
    # SHORTER neighbouring segment: on an evenly traced arc that equals the
    # vertex spacing, and at the point where a long straight meets a curve it
    # stops the straight's length from being counted as part of the curve
    # (which would make a hairpin look gentle: the dangerous direction).
    rep[1:-1] = np.minimum(seg[:-1], seg[1:])
    rep[0], rep[-1] = seg[0], seg[-1]
    return phi, rep


@dataclass
class Curve:
    idx: int
    v_start: int            # first vertex index (into the centreline)
    v_end: int              # last vertex index
    s_start: float          # chainage where the curve begins, m
    s_end: float
    direction: str          # "left" or "right" when driving in chainage direction
    deflection_deg: float
    length_m: float
    radius_avg_m: float
    radius_min_m: float
    max_vertex_gap_m: float  # coarsest vertex spacing inside the curve
    confidence: str = "high"


def find_curves(cl: Centreline, *, min_turn_deg: float = 1.0, max_radius: float = 1000.0,
                min_deflection_deg: float = 12.0, window_m: float = 30.0,
                simplify_m: float = 2.5) -> list[Curve]:
    """Group consecutive same-direction turning vertices into curves.

    A vertex belongs to a curve when its local radius (represented length /
    turning angle) is below max_radius. Runs of such vertices turning the
    same way become one curve. For each curve we report

      * radius_avg = curve length / total deflection   (the textbook definition)
      * radius_min = tightest radius over any >= window_m stretch inside it,
        which is what the driver actually has to steer through.
    """
    keep = dedupe(cl.x, cl.y)
    keep = keep[simplify(cl.x[keep], cl.y[keep], simplify_m)]
    x, y, s = cl.x[keep], cl.y[keep], cl.s[keep]
    phi, rep = vertex_curvature(x, y)
    with np.errstate(divide="ignore"):
        rad = np.where(np.abs(phi) > 1e-9, rep / np.abs(phi), np.inf)
    turning = (np.abs(phi) >= math.radians(min_turn_deg)) & (rad <= max_radius)
    sign = np.sign(phi)

    seg = np.hypot(np.diff(x), np.diff(y))
    curves: list[Curve] = []
    i, n = 1, len(x) - 1
    while i < n:
        if not turning[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and turning[j + 1] and sign[j + 1] == sign[i]:
            j += 1
        idxs = np.arange(i, j + 1)
        defl = float(np.sum(np.abs(phi[idxs])))
        if math.degrees(defl) >= min_deflection_deg:
            # the curve extends half a (short) segment either side of its
            # turning vertices; never half of a long straight
            s0 = s[i] - 0.5 * rep[i]
            s1 = s[j] + 0.5 * rep[j]
            length = float(np.sum(rep[idxs]))
            r_avg = length / defl
            # judge tightness over at least window_m, and over a longer stretch
            # on long sweeping curves so a single wobbly vertex cannot fake a hairpin
            win = min(max(window_m, 0.3 * length), 80.0)
            r_min = _tightest(phi[idxs], rep[idxs], win)
            # how finely the MAPPER traced this curve: raw OSM vertex spacing
            # inside it (before our simplification)
            ki, kj = int(keep[i]), int(keep[j])
            if kj > ki:
                raw_gap = float(np.max(np.diff(cl.s[ki:kj + 1])))
            else:
                before = cl.s[ki] - cl.s[ki - 1] if ki > 0 else np.inf
                after = cl.s[ki + 1] - cl.s[ki] if ki + 1 < len(cl.s) else np.inf
                raw_gap = float(min(before, after))
            gaps = np.array([raw_gap])
            curves.append(Curve(
                idx=len(curves) + 1,
                v_start=int(keep[i]), v_end=int(keep[j]),
                s_start=float(s0), s_end=float(s1),
                direction="left" if sign[i] > 0 else "right",
                deflection_deg=round(math.degrees(defl), 1),
                length_m=round(length, 1),
                radius_avg_m=round(r_avg, 1),
                radius_min_m=round(min(r_min, r_avg), 1),
                max_vertex_gap_m=round(float(np.max(gaps)), 1),
            ))
        i = j + 1

    for c in curves:
        c.confidence = radius_confidence(c)
    return curves


def _tightest(phi: np.ndarray, rep: np.ndarray, window_m: float) -> float:
    """Smallest (sum of length / sum of angle) over consecutive-vertex windows
    at least window_m long (or the whole curve if it is shorter)."""
    n = len(phi)
    a = np.abs(phi)
    best = float("inf")
    for i in range(n):
        L = A = 0.0
        for j in range(i, n):
            L += rep[j]; A += a[j]
            if L >= window_m or (i == 0 and j == n - 1):
                if A > 0:
                    best = min(best, L / A)
                break
    if best == float("inf"):
        best = float(np.sum(rep) / max(np.sum(a), 1e-9))
    return best


def radius_confidence(c: Curve) -> str:
    """How far to trust the radius, based on how finely the mapper traced it.
    Thresholds come from the synthetic tests (tests/test_geometry.py): with
    vertex spacing at or below ~R/2 the error stays small; above ~R it grows."""
    ratio = c.max_vertex_gap_m / max(c.radius_min_m, 1.0)
    if ratio <= 0.6:
        return "high"
    if ratio <= 1.2:
        return "medium"
    return "low"


# ------------------------------------------------------------ resampling
def resample(cl: Centreline, step: float = 10.0):
    """Points every `step` metres along the centreline (chainage, x, y, lat, lon)."""
    s_grid = np.arange(0.0, cl.length_m, step)
    if s_grid[-1] < cl.length_m:
        s_grid = np.append(s_grid, cl.length_m)
    x = np.interp(s_grid, cl.s, cl.x)
    y = np.interp(s_grid, cl.s, cl.y)
    lat, lon = unproject(x, y, cl.lat0, cl.lon0)
    return s_grid, x, y, lat, lon


def project_point_to_chainage(cl: Centreline, lat: float, lon: float):
    """Nearest chainage on the centreline and the offset distance (m)."""
    px, py = project(np.array([lat]), np.array([lon]), cl.lat0, cl.lon0)
    px, py = float(px[0]), float(py[0])
    ax, ay = cl.x[:-1], cl.y[:-1]
    bx, by = cl.x[1:], cl.y[1:]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / np.where(L2 == 0, 1, L2), 0, 1)
    qx, qy = ax + t * dx, ay + t * dy
    d = np.hypot(px - qx, py - qy)
    k = int(np.argmin(d))
    return float(cl.s[k] + t[k] * math.sqrt(L2[k])), float(d[k])
