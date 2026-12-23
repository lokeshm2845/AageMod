"""End-to-end corridor audit: centreline -> curves, villages, side roads,
descents -> risk score -> fix package with cost -> co-pilot alerts -> outputs.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

from . import geometry as G
from . import speed as S
from .recommend import Catalog, package_for

# ----------------------------------------------------------------- loading
SKIP_JOIN = {"track", "path", "footway", "cycleway", "service", "steps", "bridleway",
             "pedestrian", "construction", "proposed", "trunk", "trunk_link"}
MAJOR_JOIN = {"motorway", "primary", "secondary", "tertiary", "primary_link",
              "secondary_link", "tertiary_link"}


def load_centreline(cfg: dict, raw_dir: Path) -> tuple[G.Centreline, list[dict]]:
    data = json.loads((raw_dir / "osm_route.json").read_text(encoding="utf-8"))
    route = [e for e in data["elements"] if e["type"] == "way" and "geometry" in e
             and e.get("tags", {}).get("highway") in ("trunk", "primary", "secondary", "motorway")]
    joins = [e for e in data["elements"] if e["type"] == "way" and "geometry" not in e]
    cl = G.chain_ways(route)
    cl = G.clip_to_bbox(cl, cfg["bbox"])
    cl = G.orient(cl, start_north=True)
    return cl, joins


def fetch_elevation_for(cfg: dict, raw_dir: Path, step: float = 30.0):
    from .fetch import fetch_elevation
    cl, _ = load_centreline(cfg, raw_dir)
    s, x, y, lat, lon = G.resample(cl, step)
    pts = [(round(float(a), 6), round(float(b), 6)) for a, b in zip(lat, lon)]
    fetch_elevation(pts, raw_dir / "elevation.json")


def load_elevation(cl: G.Centreline, raw_dir: Path, s_grid: np.ndarray):
    """Elevation on s_grid, smoothed. SRTM cells are 30 m and a ghat road is a
    narrow cut on a slope, so raw values jump between the hillside above and
    the valley below; we smooth over ~300 m and only trust grades averaged
    over hundreds of metres."""
    p = raw_dir / "elevation.json"
    if not p.exists():
        return None, None
    d = json.loads(p.read_text(encoding="utf-8"))
    pts = np.array(d["points"])
    elev = np.array(d["elevation_m"], dtype=float)
    # chainage of each elevation sample (they were taken along this centreline)
    x, y = G.project(pts[:, 0], pts[:, 1], cl.lat0, cl.lon0)
    s_pts = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    ok = np.isfinite(elev)
    e = np.interp(s_grid, s_pts[ok], elev[ok])
    step = float(np.median(np.diff(s_grid)))
    w = max(3, int(round(300 / step)) | 1)
    ker = np.ones(w) / w
    pad = w // 2
    es = np.convolve(np.pad(e, pad, mode="edge"), ker, mode="valid")
    grade = np.gradient(es, s_grid) * 100.0
    return es, grade


def load_context(cfg: dict, raw_dir: Path, cl: G.Centreline) -> list[dict]:
    out = []
    p = raw_dir / "osm_context.json"
    elems = json.loads(p.read_text(encoding="utf-8"))["elements"] if p.exists() else []
    for e in elems:
        t = e.get("tags", {})
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lon = e.get("lon", e.get("center", {}).get("lon"))
        if lat is None:
            continue
        if "place" in t:
            kind = "town" if t["place"] in ("city", "town") else (
                "village" if t["place"] in ("village", "suburb", "neighbourhood") else "hamlet")
        elif t.get("amenity") in ("school", "college", "kindergarten"):
            kind = "school"
        elif t.get("amenity") in ("hospital", "clinic", "doctors"):
            kind = "health"
        elif t.get("amenity") in ("marketplace", "bus_station", "fuel", "place_of_worship") or t.get("highway") == "bus_stop":
            kind = "activity"
        elif t.get("landuse") == "residential":
            kind = "residential"
        elif "building" in t:
            kind = "building"
        else:
            continue
        s, off = G.project_point_to_chainage(cl, lat, lon)
        out.append({"kind": kind, "name": t.get("name", ""), "lat": lat, "lon": lon,
                    "s": s, "offset_m": off, "source": "OpenStreetMap"})
    # optional district-supplied settlements (e.g. Census 2011 village points)
    extra = raw_dir.parent.parent / "settlements" / f"{cfg['id']}.csv"
    if extra.exists():
        with extra.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                s, off = G.project_point_to_chainage(cl, float(r["lat"]), float(r["lon"]))
                out.append({"kind": r.get("kind", "village"), "name": r.get("name", ""),
                            "lat": float(r["lat"]), "lon": float(r["lon"]), "s": s,
                            "offset_m": off, "source": r.get("source", "district list")})
    return out


def find_junctions(cl: G.Centreline, joins: list[dict]) -> list[dict]:
    idx = {nid: i for i, nid in enumerate(cl.node_ids)}
    found = []
    for w in joins:
        hw = w.get("tags", {}).get("highway", "")
        if hw in SKIP_JOIN:
            continue
        for nid in w.get("nodes", []):
            if nid in idx:
                i = idx[nid]
                if i == 0 or i == len(cl.node_ids) - 1:
                    continue
                found.append({"s": float(cl.s[i]), "lat": float(cl.lat[i]), "lon": float(cl.lon[i]),
                              "road_class": hw, "name": w.get("tags", {}).get("name", ""),
                              "major": hw in MAJOR_JOIN})
    found.sort(key=lambda j: j["s"])
    merged = []
    for j in found:
        if merged and j["s"] - merged[-1]["s"] < 40:
            merged[-1]["major"] |= j["major"]
            continue
        merged.append(j)
    return merged


# ---------------------------------------------------------------- zones
def habitation_zones(ctx: list[dict], junctions: list[dict], target_kmh: float) -> list[dict]:
    spans = []
    rules = {  # kind: (max offset from road m, half-length of zone m)
        "town": (1500, 700), "village": (800, 300), "hamlet": (500, 200),
        "school": (200, 150), "health": (200, 150), "activity": (150, 120),
        "residential": (150, 200),
    }
    for c in ctx:
        if c["kind"] in rules:
            max_off, half = rules[c["kind"]]
            if c["offset_m"] <= max_off:
                spans.append((c["s"] - half, c["s"] + half, c))
    # clusters of roadside buildings
    b = sorted(c["s"] for c in ctx if c["kind"] == "building" and c["offset_m"] <= 80)
    i = 0
    while i < len(b):
        j = i
        while j + 1 < len(b) and b[j + 1] - b[i] <= 300:
            j += 1
        if j - i + 1 >= 3:
            spans.append((b[i] - 100, b[j] + 100, {"kind": "building_cluster", "name": "",
                                                    "s": (b[i] + b[j]) / 2}))
        i = j + 1
    spans.sort(key=lambda t: t[0])
    zones = []
    for a, e, c in spans:
        if zones and a <= zones[-1]["s_end"]:
            z = zones[-1]
            z["s_end"] = max(z["s_end"], e)
            z["features"].append(c)
        else:
            zones.append({"s_start": a, "s_end": e, "features": [c]})
    for z in zones:
        kinds = {f["kind"] for f in z["features"]}
        names = [f["name"] for f in z["features"] if f.get("name")]
        settle = [f["name"] for f in z["features"] if f.get("name") and f["kind"] in ("town", "village", "hamlet")]
        z["name"] = settle[0] if settle else (f"{names[0]} area" if names else "Roadside habitation")
        z["is_town"] = "town" in kinds
        z["target_kmh"] = 50 if z["is_town"] else target_kmh
        z["has_school"] = "school" in kinds
        z["has_health"] = "health" in kinds
        z["has_activity"] = "activity" in kinds
        z["junctions"] = sum(1 for j in junctions if z["s_start"] <= j["s"] <= z["s_end"])
    return zones


def descent_zones(s_grid, elev, grade, min_len=800.0, grade_thr=-4.0, min_drop=60.0):
    """Sustained downhill stretches (in the direction of travel, and also the
    reverse direction, since a descent one way is a descent for the other
    carriageway's traffic coming the other way)."""
    zones = []
    if elev is None:
        return zones
    for direction in (1, -1):
        g = grade * direction
        down = g <= grade_thr
        i, n = 0, len(s_grid)
        while i < n:
            if not down[i]:
                i += 1
                continue
            j = i
            # allow short (<150 m) flatter interruptions inside a descent
            while j + 1 < n and (down[j + 1] or _short_gap(down, j + 1, s_grid, 150)):
                j += 1
            L = s_grid[j] - s_grid[i]
            drop = abs(elev[j] - elev[i])
            if L >= min_len and drop >= min_drop:
                zones.append({"s_start": float(s_grid[i]), "s_end": float(s_grid[j]),
                              "length_m": float(L), "drop_m": float(drop),
                              "avg_grade_pct": float(round(-drop / L * 100, 1)),
                              "max_grade_pct": float(round(-np.max(g[i:j + 1] * -1), 1)),
                              "downhill_direction": "towards end" if direction == 1 else "towards start"})
            i = j + 1
    return zones


def _short_gap(down, k, s_grid, max_gap):
    j = k
    while j < len(down) and not down[j]:
        j += 1
    return j < len(down) and s_grid[j] - s_grid[k] <= max_gap


# ---------------------------------------------------------------- the audit
def run_audit(cfg: dict, raw_dir: Path, root: Path, write: bool = True, quiet: bool = False) -> dict:
    out_dir = root / "outputs" / cfg["id"]
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
    v_des = float(cfg["desired_speed_kmh"])
    target = float(cfg.get("village_target_speed_kmh", 40))

    cl, joins = load_centreline(cfg, raw_dir)
    s_grid, gx, gy, glat, glon = G.resample(cl, 10.0)
    elev, grade = load_elevation(cl, raw_dir, s_grid)
    ctx = load_context(cfg, raw_dir, cl)
    junctions = find_junctions(cl, joins)
    curves = G.find_curves(cl)
    zones = habitation_zones(ctx, junctions, target)
    descents = descent_zones(s_grid, elev, grade)
    lit_any = any(t.get("lit") == "yes" for t in cl.vertex_tags)
    catalog = Catalog.load(root / "data" / "intervention_costs.csv")

    def grade_at(a, b):
        if grade is None:
            return 0.0
        m = (s_grid >= a) & (s_grid <= b)
        return float(np.mean(grade[m])) if m.any() else float(np.interp((a + b) / 2, s_grid, grade))

    def in_descent(s):
        return any(d["s_start"] <= s <= d["s_end"] for d in descents)

    # ---- curves: safe speed, approach speed, consistency
    rows = []
    prev_end, prev_exit = -1e9, v_des
    for k, c in enumerate(curves):
        v_safe = S.curve_safe_speed(c.radius_min_m)
        tangent = c.s_start - prev_end if k else 1e6
        v_app = S.approach_speed(prev_exit, tangent, v_des)
        dv = v_app - v_safe
        gr = grade_at(c.s_start - 100, c.s_end)
        near_rev = any(abs(o.s_start - c.s_end) < 100 or abs(c.s_start - o.s_end) < 100
                       for o in curves if o is not c and o.direction != c.direction)
        rows.append({
            "type": "curve", "curve": c, "v_safe": v_safe, "v_app": v_app, "dv": dv,
            "band": S.consistency_band(dv), "advisory": S.advisory_speed(c.radius_min_m, v_des),
            "grade": gr, "reverse": near_rev, "descent": in_descent((c.s_start + c.s_end) / 2),
        })
        prev_end = c.s_end
        prev_exit = min(v_safe, v_des)

    hotspots = []
    for r in rows:
        c = r["curve"]
        if r["v_safe"] >= v_des - 2:          # the curve does not ask for a slower speed
            continue
        score = min(max(r["dv"], 0), 40) / 40 * 55
        score += 10 if c.radius_min_m < 50 else (5 if c.radius_min_m < 80 else 0)
        downhill = abs(r["grade"]) >= 4
        score += 15 if abs(r["grade"]) >= 6 else (10 if downhill else 0)
        score += 5 if r["descent"] else 0
        score += 5 if r["reverse"] else 0
        score += 0 if lit_any else 5
        score = min(score, 100)
        if r["band"] == "good" and score < 30:
            continue
        hotspots.append(_hotspot(
            kind="curve", s0=c.s_start, s1=c.s_end, cl=cl, score=score,
            title=f"{'Hairpin' if c.deflection_deg >= 120 and c.radius_min_m < 50 else 'Sharp'} {c.direction}-hand curve",
            advisory=r["advisory"], approach=r["v_app"], safe=r["v_safe"],
            facts={"radius_m": c.radius_min_m, "radius_avg_m": c.radius_avg_m,
                   "deflection_deg": c.deflection_deg, "length_m": c.length_m,
                   "speed_drop_kmh": round(r["dv"], 1), "consistency": r["band"],
                   "grade_pct": round(r["grade"], 1), "reverse_curve_nearby": r["reverse"],
                   "on_long_descent": r["descent"], "unlit": not lit_any,
                   "map_confidence": c.confidence, "vertex_gap_m": c.max_vertex_gap_m},
        ))

    for z in zones:
        a, b = z["s_start"], z["s_end"]
        m = (s_grid >= a) & (s_grid <= b)
        v_app = v_des  # straight-road free speed is what villages see (no geometric reason to slow)
        dv = v_app - z["target_kmh"]
        score = 35 + min(max(dv, 0), 30) / 30 * 25
        score += 10 if z["has_school"] or z["has_health"] else 0
        score += 5 if z["has_activity"] else 0
        score += min(2 * z["junctions"], 10)
        score += 0 if lit_any else 5
        hotspots.append(_hotspot(
            kind="habitation", s0=a, s1=b, cl=cl, score=min(score, 100),
            title=f"Highway through {z['name']}" if z["name"] != "Roadside habitation" else "Highway through roadside habitation",
            advisory=int(z["target_kmh"]), approach=v_app, safe=z["target_kmh"],
            facts={"length_m": round(b - a), "school": z["has_school"], "health": z["has_health"],
                   "market_or_bus_stop": z["has_activity"], "side_roads": z["junctions"],
                   "speed_drop_kmh": round(dv, 1), "evidence": sorted({f["kind"] for f in z["features"]}),
                   "unlit": not lit_any},
        ))

    covered = [(h["s_start"], h["s_end"]) for h in hotspots if h["kind"] == "habitation"]
    for j in junctions:
        if any(a <= j["s"] <= b for a, b in covered):
            continue
        v_app = v_des
        score = 25 + min(max(v_app - 50, 0), 20) / 20 * 15 + (10 if j["major"] else 0) + (0 if lit_any else 5)
        hotspots.append(_hotspot(
            kind="side_road", s0=j["s"] - 60, s1=j["s"] + 60, cl=cl, score=score,
            title=("Junction with " + (j["name"] or j["road_class"] + " road")) if j["major"]
                  else "Village access road joins at speed",
            advisory=50, approach=v_app, safe=50,
            facts={"road_class": j["road_class"], "major_road": j["major"],
                   "speed_drop_kmh": round(v_app - 50, 1), "unlit": not lit_any},
        ))

    for d in descents:
        tight = [h for h in hotspots if h["kind"] == "curve" and d["s_start"] <= h["s_start"] <= d["s_end"]
                 and h["facts"]["consistency"] != "good"]
        score = 30 + min(d["drop_m"] / 10, 30) + min(5 * len(tight), 20) + min(abs(d["avg_grade_pct"]), 10)
        hotspots.append(_hotspot(
            kind="descent", s0=d["s_start"], s1=d["s_end"], cl=cl, score=min(score, 100),
            title=f"Long descent: {d['drop_m']:.0f} m drop over {d['length_m'] / 1000:.1f} km",
            advisory=40, approach=None, safe=None,
            facts={"drop_m": round(d["drop_m"]), "length_m": round(d["length_m"]),
                   "avg_grade_pct": d["avg_grade_pct"], "downhill": d["downhill_direction"],
                   "risky_curves_on_descent": len(tight)},
        ))

    for h in hotspots:
        h["severity"] = ("critical" if h["score"] >= 70 else "high" if h["score"] >= 50
                         else "medium" if h["score"] >= 30 else "low")
        pkg = package_for(h, catalog, cfg)
        h["fix"] = pkg
    hotspots.sort(key=lambda h: -h["score"])
    for i, h in enumerate(hotspots, 1):
        h["rank"] = i
        h["id"] = f"{h['kind'][0].upper()}{i:03d}"

    # ---- advisory speed profile (what the co-pilot asks the driver to hold)
    limits = [(r["curve"].s_start, r["curve"].s_end, r["advisory"]) for r in rows if r["v_safe"] < v_des]
    limits += [(z["s_start"], z["s_end"], z["target_kmh"]) for z in zones]
    profile = S.advisory_profile(s_grid, limits, v_des)

    summary = _summary(cfg, cl, curves, rows, hotspots, zones, junctions, descents, ctx, v_des)
    result = {
        "corridor": {**{k: cfg[k] for k in ("id", "name", "state", "districts", "road_ref", "notes")},
                     "figure": cfg.get("figure", {})},
        "assumptions": {
            "desired_speed_kmh": v_des, "village_target_kmh": target,
            "superelevation": S.SUPERELEVATION, "side_friction": S.SIDE_FRICTION,
            "accel_ms2": S.ACCEL_MS2, "comfort_decel_ms2": S.COMFORT_DECEL_MS2,
            "reaction_s": S.REACTION_S,
        },
        "summary": summary,
        "path": {"s": _r(s_grid, 0), "lat": _r(glat, 5), "lon": _r(glon, 5),
                 "elev": _r(elev, 0) if elev is not None else None,
                 "grade": _r(grade, 1) if grade is not None else None,
                 "advisory": _r(profile, 0)},
        "hotspots": [_public(h) for h in hotspots],
        "curves": [{"id": c.idx, "s0": round(c.s_start), "s1": round(c.s_end),
                    "R": c.radius_min_m, "Ravg": c.radius_avg_m, "defl": c.deflection_deg,
                    "dir": c.direction, "v_safe": round(r["v_safe"]), "v_app": round(r["v_app"]),
                    "band": r["band"], "adv": r["advisory"], "conf": c.confidence}
                   for c, r in zip(curves, rows)],
        "junctions": [{"s": round(j["s"]), "class": j["road_class"], "major": j["major"]} for j in junctions],
        "sources": [
            "Road geometry, side roads, places: (c) OpenStreetMap contributors, ODbL 1.0",
            "Elevation: NASA SRTM 30 m via OpenTopoData (public domain)",
            "Curve speed: IRC:73 / IRC:38 V^2/127R = e + f",
            "Consistency bands: Lamm et al., design-consistency criteria (10 / 20 km/h)",
        ],
    }
    if write:
        _write_outputs(result, hotspots, out_dir, root, cfg)
        from .figures import make_all
        make_all(json.loads((out_dir / "audit.json").read_text(encoding="utf-8")), out_dir)
    if not quiet:
        print(json.dumps(summary, indent=2))
    return result


def sensitivity(cfg: dict, raw_dir: Path, root: Path, speeds=(60, 70, 80)) -> list[dict]:
    """Re-run the audit at different free-flow speeds. We do not have measured
    speeds on NH-157, so this shows how much the ranking depends on that guess."""
    base = run_audit(dict(cfg), raw_dir, root, write=False, quiet=True)
    top_base = {(h["kind"], round(h["s_start"])) for h in base["hotspots"][:20]}
    rows = []
    for v in speeds:
        c = dict(cfg); c["desired_speed_kmh"] = v
        r = run_audit(c, raw_dir, root, write=False, quiet=True)
        top = {(h["kind"], round(h["s_start"])) for h in r["hotspots"][:20]}
        S = r["summary"]
        rows.append({"free_speed_kmh": v, "curves_needing_slowdown": S["curves_slower_than_free_speed"],
                     "poor_curves": S["curves_poor"], "critical": S["hotspots_by_severity"]["critical"],
                     "high": S["hotspots_by_severity"]["high"], "hotspots": S["hotspots_total"],
                     "cost_critical_high_inr": S["fix_cost_inr_critical_and_high"],
                     "top20_overlap_with_70": len(top & top_base)})
    out = root / "results"
    out.mkdir(exist_ok=True)
    lines = ["# Sensitivity to the assumed free-flow speed", "",
             "| Free speed | curves needing a slowdown | poor-consistency curves | critical | high | all hotspots | cost to fix critical+high | top-20 overlap with 70 km/h run |",
             "|---|---|---|---|---|---|---|---|"]
    for r_ in rows:
        lines.append(f"| {r_['free_speed_kmh']} km/h | {r_['curves_needing_slowdown']} | {r_['poor_curves']} | {r_['critical']} | {r_['high']} | {r_['hotspots']} | Rs {r_['cost_critical_high_inr'] / 1e5:.1f} lakh | {r_['top20_overlap_with_70']}/20 |")
    (out / f"sensitivity_{cfg['id']}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return rows


def _hotspot(kind, s0, s1, cl, score, title, advisory, approach, safe, facts):
    sm = (s0 + s1) / 2
    lat = float(np.interp(sm, cl.s, cl.lat))
    lon = float(np.interp(sm, cl.s, cl.lon))
    return {"kind": kind, "s_start": float(max(s0, 0)), "s_end": float(min(s1, cl.length_m)),
            "lat": lat, "lon": lon, "score": round(float(score), 1), "title": title,
            "advisory_kmh": advisory, "approach_kmh": None if approach is None else round(approach),
            "safe_kmh": None if safe is None else round(safe), "facts": facts}


def _public(h):
    out = {k: v for k, v in h.items()}
    out["km"] = round(h["s_start"] / 1000, 2)
    return out


def _r(a, nd):
    if a is None:
        return None
    return [round(float(v), nd) if nd else int(round(float(v))) for v in a]


def _summary(cfg, cl, curves, rows, hotspots, zones, junctions, descents, ctx, v_des):
    by_sev = {s: sum(1 for h in hotspots if h["severity"] == s) for s in ("critical", "high", "medium", "low")}
    by_kind = {k: sum(1 for h in hotspots if h["kind"] == k) for k in ("curve", "habitation", "side_road", "descent")}
    cost = sum(h["fix"]["cost_inr"] for h in hotspots if h["severity"] in ("critical", "high", "medium"))
    cost_ch = sum(h["fix"]["cost_inr"] for h in hotspots if h["severity"] in ("critical", "high"))
    conf = {c: sum(1 for x in curves if x.confidence == c) for c in ("high", "medium", "low")}
    return {
        "length_km": round(cl.length_m / 1000, 1),
        "curves_found": len(curves),
        "curves_slower_than_free_speed": sum(1 for r in rows if r["v_safe"] < v_des),
        "curves_poor": sum(1 for r in rows if r["band"] == "poor"),
        "curves_fair": sum(1 for r in rows if r["band"] == "fair"),
        "curve_map_confidence": conf,
        "habitation_zones": len(zones),
        "side_road_junctions": len(junctions),
        "long_descents": len(descents),
        "hotspots_total": len(hotspots),
        "hotspots_by_severity": by_sev,
        "hotspots_by_kind": by_kind,
        "fix_cost_inr_medium_and_above": int(cost),
        "fix_cost_inr_critical_and_high": int(cost_ch),
        "fix_cost_inr_per_km": int(cost / max(cl.length_m / 1000, 1e-9)),
        "roadside_features_used": len(ctx),
    }


def _write_outputs(result, hotspots, out_dir: Path, root: Path, cfg: dict):
    (out_dir / "audit.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    web_dir = root / "web" / "data"
    web_dir.mkdir(parents=True, exist_ok=True)
    (web_dir / f"{cfg['id']}.js").write_text(
        "window.AAGEMOD = window.AAGEMOD || {};\nwindow.AAGEMOD[" + json.dumps(cfg["id"]) + "] = "
        + json.dumps(result, separators=(",", ":")) + ";\n", encoding="utf-8")
    ids = sorted(p.stem for p in web_dir.glob("*.js") if p.stem != "index")
    if cfg["id"] in ids:  # the corridor just audited is shown first
        ids.remove(cfg["id"]); ids.insert(0, cfg["id"])
    if "nh157_kalinga_ghat" in ids:  # the flagship case study stays first
        ids.remove("nh157_kalinga_ghat"); ids.insert(0, "nh157_kalinga_ghat")
    (web_dir / "index.js").write_text("window.AAGEMOD_CORRIDORS = " + json.dumps(ids) + ";\n", encoding="utf-8")

    with (out_dir / "hotspots.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "id", "severity", "score", "type", "title", "km_start", "km_end", "lat", "lon",
                    "advisory_kmh", "approach_kmh", "safe_kmh", "fix_items", "fix_cost_inr", "notes"])
        for h in hotspots:
            w.writerow([h["rank"], h["id"], h["severity"], h["score"], h["kind"], h["title"],
                        round(h["s_start"] / 1000, 2), round(h["s_end"] / 1000, 2),
                        round(h["lat"], 6), round(h["lon"], 6), h["advisory_kmh"], h["approach_kmh"],
                        h["safe_kmh"], "; ".join(f"{i['qty']} x {i['item']}" for i in h["fix"]["items"]),
                        h["fix"]["cost_inr"], " | ".join(h["fix"].get("notes", []))])

    feats = []
    for h in hotspots:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]},
                      "properties": {k: h[k] for k in ("id", "rank", "severity", "score", "kind", "title",
                                                        "advisory_kmh")} | {"fix_cost_inr": h["fix"]["cost_inr"]}})
    p = result["path"]
    feats.append({"type": "Feature", "geometry": {"type": "LineString",
                                                  "coordinates": [[a, b] for a, b in zip(p["lon"], p["lat"])]},
                  "properties": {"name": result["corridor"]["name"]}})
    (out_dir / "hotspots.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}),
                                              encoding="utf-8")
