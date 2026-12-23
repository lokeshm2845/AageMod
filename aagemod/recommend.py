"""Turn a hotspot into a work order: which low-cost fixes, how many, what cost.

Every fix here is a standard Indian Roads Congress device that a district PWD
or NH division already buys (signs, chevrons, road studs, bar markings). No new
hardware is needed on the road. Unit costs live in data/intervention_costs.csv
and are indicative; a district should swap in its own Schedule of Rates.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Catalog:
    items: dict

    @classmethod
    def load(cls, path: Path) -> "Catalog":
        with path.open(encoding="utf-8") as fh:
            rows = {r["key"]: r for r in csv.DictReader(fh)}
        for r in rows.values():
            r["unit_cost_inr"] = float(r["unit_cost_inr"])
        return cls(rows)

    def line(self, key: str, qty: float) -> dict:
        r = self.items[key]
        q = int(math.ceil(qty))
        return {"key": key, "item": r["item"], "unit": r["unit"], "qty": q,
                "unit_cost_inr": int(r["unit_cost_inr"]), "cost_inr": int(q * r["unit_cost_inr"])}


def chevron_spacing_m(advisory_kmh: float) -> float:
    """Closer chevrons on slower curves so 2-3 are always in view
    (follows the shape of IRC:67 / MUTCD spacing tables)."""
    return max(10.0, min(40.0, 0.6 * advisory_kmh))


def package_for(h: dict, cat: Catalog, cfg: dict) -> dict:
    kind, sev = h["kind"], h["severity"]
    L = max(h["s_end"] - h["s_start"], 20.0)
    items, conditional, notes = [], [], []

    if kind == "curve":
        adv = h["advisory_kmh"]
        f = h["facts"]
        strong = sev in ("critical", "high")
        items.append(cat.line("curve_sign", 2))
        items.append(cat.line("advisory_plate", 2))
        spacing = chevron_spacing_m(adv) * (1.0 if strong else 1.5)
        items.append(cat.line("chevron", max(3, L / spacing + 1)))
        studs_lines = 3 if strong else 1
        items.append(cat.line("rrpm", studs_lines * (L + 120) / 9))
        if strong:
            items.append(cat.line("lines", L + 120))
            items.append(cat.line("bar_markings", 2))
        if f.get("on_long_descent") or abs(f.get("grade_pct", 0)) >= 4:
            conditional.append(cat.line("crash_barrier", L + 40))
            notes.append("Curve on a descent: check the valley side for a drop and fit crash barrier if there is one")
        if f.get("map_confidence") == "low":
            notes.append("Map traced coarsely here: confirm radius on site before ordering signs")
        notes.append(f"Advisory speed plate: {adv} km/h")
        notes.append("Night: chevrons + road studs make the curve visible in headlights")

    elif kind == "habitation":
        f = h["facts"]
        items.append(cat.line("speed_limit_sign", 2))
        items.append(cat.line("gateway_sign", 2))
        items.append(cat.line("bar_markings", 2))
        if sev in ("critical", "high"):
            items.append(cat.line("blinker", 2))
        crossings = max(1, int(f.get("school", False)) + int(f.get("health", False))
                        + int(f.get("market_or_bus_stop", False)))
        items.append(cat.line("zebra", crossings))
        items.append(cat.line("lines", L))
        notes.append(f"Speed limit {h['advisory_kmh']} km/h through the settlement")
        if f.get("school"):
            notes.append("School nearby: add 'School ahead' signs and a raised crossing if the PWD allows")

    elif kind == "side_road":
        items.append(cat.line("side_road_sign", 2))
        items.append(cat.line("stop_sign", 1))
        items.append(cat.line("rrpm", 20))
        if h["facts"].get("major_road"):
            items.append(cat.line("bar_markings", 2))
        notes.append("Sight-line check: clear vegetation for 100 m either side of the side road")

    elif kind == "descent":
        f = h["facts"]
        n_signs = 1 + int(f["length_m"] // 1000)
        items.append(cat.line("low_gear_sign", n_signs))
        if f["drop_m"] >= 150:
            items.append(cat.line("brake_check_bay", 1))
            notes.append("Mandatory brake-check stop for buses and trucks at the top")
        notes.append("Heavy vehicles: 'use low gear' every km; if crashes continue, a gravel arrester bed "
                     "(major work, needs a detailed project report) is the next step")

    cost = sum(i["cost_inr"] for i in items)
    return {"items": items, "conditional": conditional, "notes": notes, "cost_inr": int(cost),
            "conditional_cost_inr": int(sum(i["cost_inr"] for i in conditional))}
