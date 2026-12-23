"""Measure how accurately AageMod recovers curve radius from a traced map.

We build synthetic roads whose true geometry we know (straight - arc of radius
R - straight), "trace" them the way an OSM volunteer would (vertices every g
metres along the arc, each nudged by GPS/imagery noise), run the same
find_curves() used on real data, and compare.

This answers two honest questions for the README:
  1. When the map is traced finely, is the maths right?
  2. When the map is traced coarsely (common on rural Indian roads), how wrong
     does it get, and in which direction?
"""

from __future__ import annotations

import math

import numpy as np

from .geometry import Centreline, _finish, find_curves, unproject
from .speed import curve_safe_speed


def synthetic_road(R: float, deflection_deg: float, gap: float, noise_m: float,
                   rng: np.random.Generator, tangent: float = 300.0):
    """Vertices of straight-arc-straight, ~gap metres apart, with noise."""
    pts = []
    # approach straight along +x, ending at origin
    for d in np.arange(-tangent, 0, max(gap, 20.0)):
        pts.append((d, 0.0))
    # arc turning left, centre at (0, R)
    defl = math.radians(deflection_deg)
    arc_len = R * defl
    n_seg = max(1, int(round(arc_len / gap)))
    for k in range(n_seg + 1):
        a = defl * k / n_seg
        pts.append((R * math.sin(a), R - R * math.cos(a)))
    # exit straight
    ex, ey = pts[-1]
    hx, hy = math.cos(defl), math.sin(defl)
    for d in np.arange(max(gap, 20.0), tangent, max(gap, 20.0)):
        pts.append((ex + hx * d, ey + hy * d))
    xy = np.array(pts)
    xy += rng.normal(0, noise_m, xy.shape)
    return xy


def run_case(R, deflection_deg, gap, noise_m, trials=40, seed=7):
    rng = np.random.default_rng(seed)
    est_min, est_avg, found = [], [], 0
    for _ in range(trials):
        xy = synthetic_road(R, deflection_deg, gap, noise_m, rng)
        lat, lon = unproject(xy[:, 0], xy[:, 1], 20.0, 84.0)
        cl = Centreline(lat=np.asarray(lat), lon=np.asarray(lon), node_ids=list(range(len(xy))),
                        vertex_tags=[{}] * len(xy))
        _finish(cl)
        curves = find_curves(cl)
        if not curves:
            continue
        c = max(curves, key=lambda c: c.deflection_deg)
        found += 1
        est_min.append(c.radius_min_m)
        est_avg.append(c.radius_avg_m)
    if not found:
        return None
    est_min, est_avg = np.array(est_min), np.array(est_avg)
    v_true = curve_safe_speed(R)
    v_est = np.array([curve_safe_speed(r) for r in est_min])
    return {
        "R_true": R, "gap_m": gap, "noise_m": noise_m, "deflection_deg": deflection_deg,
        "detected_pct": round(100 * found / trials, 1),
        "R_min_median": round(float(np.median(est_min)), 1),
        "R_min_err_pct": round(float(np.median(np.abs(est_min - R) / R * 100)), 1),
        "R_avg_err_pct": round(float(np.median(np.abs(est_avg - R) / R * 100)), 1),
        "safe_speed_true": round(v_true, 1),
        "safe_speed_err_kmh": round(float(np.median(np.abs(v_est - v_true))), 1),
        "safe_speed_bias_kmh": round(float(np.median(v_est - v_true)), 1),
    }


def grid(noise_m=1.5):
    rows = []
    for R in (25, 40, 60, 100, 200, 400):
        for gap in (5, 10, 20, 40, 80):
            defl = 90 if R <= 100 else 45
            r = run_case(R, defl, gap, noise_m)
            if r:
                rows.append(r)
    return rows


def write_report(out_dir):
    """Run the grid at three noise levels; write CSV + a short markdown table."""
    import csv
    from pathlib import Path
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for noise in (0.0, 1.0, 2.0):
        for r in grid(noise):
            rows.append(r)
    with (out_dir / "geometry_validation.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    def cell(R, gap, noise):
        for r in rows:
            if r["R_true"] == R and r["gap_m"] == gap and r["noise_m"] == noise:
                return f"{r['safe_speed_bias_kmh']:+.0f}"
        return "-"

    lines = ["# Curve-radius accuracy on synthetic roads", "",
             "Median error of the **safe speed** AageMod computes (km/h; + means we say the curve is safer "
             "than it is, which is the dangerous direction). 30 random traces per cell.", ""]
    for noise in (0.0, 1.0, 2.0):
        lines += [f"## Vertex noise {noise} m", "",
                  "| True radius | safe speed | 5 m | 10 m | 20 m | 40 m | 80 m vertex spacing |",
                  "|---|---|---|---|---|---|---|"]
        for R in (25, 40, 60, 100, 200, 400):
            v = next(r["safe_speed_true"] for r in rows if r["R_true"] == R)
            lines.append(f"| {R} m | {v:.0f} km/h | " + " | ".join(cell(R, g, noise) for g in (5, 10, 20, 40, 80)) + " |")
        lines.append("")
    (out_dir / "geometry_validation.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return rows


if __name__ == "__main__":
    for r in grid():
        print(r)
