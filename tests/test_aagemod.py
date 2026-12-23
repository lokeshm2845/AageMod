"""Run with:  python -m pytest -q"""

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from aagemod import geometry as G
from aagemod import speed as S
from aagemod.validate import run_case, synthetic_road

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------ speed physics
def test_irc_safe_speed_formula():
    # V = sqrt(127 * R * (e + f)), e = 0.07, f = 0.15
    assert S.curve_safe_speed(100) == pytest.approx(math.sqrt(127 * 100 * 0.22), rel=1e-9)
    assert S.curve_safe_speed(30) == pytest.approx(28.9, abs=0.1)


def test_advisory_rounds_down_to_5_and_caps():
    assert S.advisory_speed(30, 70) == 25
    assert S.advisory_speed(5000, 70) == 70


def test_lamm_bands():
    assert S.consistency_band(8) == "good"
    assert S.consistency_band(15) == "fair"
    assert S.consistency_band(25) == "poor"


def test_profile_slows_before_zone_within_comfort():
    s = np.arange(0, 2000, 10.0)
    v = S.advisory_profile(s, [(1000, 1100, 30)], 70)
    assert v[(s >= 1000) & (s <= 1100)].max() <= 30 + 1e-6
    # deceleration between samples never exceeds the comfortable limit
    ms = v / 3.6
    decel = (ms[:-1] ** 2 - ms[1:] ** 2) / (2 * np.diff(s))
    assert decel.max() <= S.COMFORT_DECEL_MS2 + 1e-6
    assert v[0] == pytest.approx(70)


# --------------------------------------------------------------- geometry
def _cl_from_xy(xy):
    lat, lon = G.unproject(xy[:, 0], xy[:, 1], 20.0, 84.0)
    cl = G.Centreline(lat=np.asarray(lat), lon=np.asarray(lon), node_ids=list(range(len(xy))),
                      vertex_tags=[{}] * len(xy))
    G._finish(cl)
    return cl


def test_clean_trace_recovers_radius_within_5pct():
    r = run_case(R=60, deflection_deg=90, gap=20, noise_m=0.0, trials=5)
    assert r["detected_pct"] == 100
    assert abs(r["R_min_median"] - 60) / 60 < 0.05


def test_noisy_trace_safe_speed_within_5kmh_and_conservative():
    # 1 m mapping wobble, vertices every 20 m: radius comes out a bit tight,
    # so the safe speed errs low (the safe direction), by no more than 5 km/h
    r = run_case(R=60, deflection_deg=90, gap=20, noise_m=1.0, trials=20)
    assert r["detected_pct"] == 100
    assert r["safe_speed_err_kmh"] <= 5
    assert r["safe_speed_bias_kmh"] <= 0.5


def test_straight_road_with_noise_has_no_sharp_curves():
    rng = np.random.default_rng(1)
    xy = np.column_stack([np.arange(0, 2000, 25.0), np.zeros(80)]) + rng.normal(0, 1.0, (80, 2))
    curves = G.find_curves(_cl_from_xy(xy))
    assert all(c.radius_min_m > 300 for c in curves)


def test_coarse_hairpin_is_flagged_low_confidence():
    rng = np.random.default_rng(2)
    xy = synthetic_road(R=25, deflection_deg=150, gap=80, noise_m=0.0, rng=rng)
    curves = G.find_curves(_cl_from_xy(xy))
    c = max(curves, key=lambda c: c.deflection_deg)
    assert c.confidence in ("medium", "low")


def test_chain_ways_joins_reversed_pieces():
    def way(i, nodes, pts):
        return {"id": i, "nodes": nodes, "geometry": [{"lat": a, "lon": b} for a, b in pts], "tags": {}}
    w1 = way(1, [1, 2, 3], [(20.0, 84.0), (20.001, 84.0), (20.002, 84.0)])
    w2 = way(2, [5, 4, 3], [(20.004, 84.0), (20.003, 84.0), (20.002, 84.0)])  # stored backwards
    cl = G.chain_ways([w1, w2])
    assert cl.node_ids in ([1, 2, 3, 4, 5], [5, 4, 3, 2, 1])
    assert cl.length_m == pytest.approx(4 * 111.2, rel=0.01)


# --------------------------------------------------------- full pipeline
@pytest.mark.skipif(not (ROOT / "data/raw/nh157_kalinga_ghat/osm_route.json").exists(),
                    reason="cached OSM data not present")
def test_pipeline_runs_offline_and_finds_the_ghat(tmp_path):
    from aagemod.pipeline import run_audit
    (tmp_path / "data").mkdir()
    shutil.copy(ROOT / "data/intervention_costs.csv", tmp_path / "data")
    cfg = json.loads((ROOT / "configs/nh157_kalinga_ghat.json").read_text(encoding="utf-8"))
    res = run_audit(cfg, ROOT / "data/raw/nh157_kalinga_ghat", tmp_path, write=False, quiet=True)
    crit = [h for h in res["hotspots"] if h["severity"] == "critical"]
    assert len(crit) >= 5
    # most critical hotspots fall on the ghat descent (km 41.5 - 49.6)
    in_ghat = [h for h in crit if 41_500 <= h["s_start"] <= 49_600]
    assert len(in_ghat) / len(crit) >= 0.6
    assert any(h["kind"] == "descent" for h in res["hotspots"])
    for h in res["hotspots"]:
        assert h["fix"]["cost_inr"] > 0


def test_back_to_back_zones_capped_at_entry():
    # a 35 km/h curve ending 3 m before a 15 km/h hairpin, hairpin starting off-grid
    s = np.arange(0, 1000, 10.0)
    v = S.advisory_profile(s, [(500, 578, 35), (581, 700, 15)], 70)
    assert np.interp(581, s, v) <= 15 + 1e-6
