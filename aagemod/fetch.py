"""Download the open data a corridor audit needs and cache it under data/raw/.

Two public sources, both free:
  * OpenStreetMap via the Overpass API: the highway itself, the roads that join
    it, and the villages, schools, bus stops and markets beside it.
  * SRTM 30 m elevation via the OpenTopoData API: the vertical profile, so we
    can find long descents where heavy vehicles lose their brakes.

Everything is cached, so the audit itself runs offline and reproducibly from
the files shipped in the repository.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

USER_AGENT = "AageMod-PoC/0.9 (road-safety research prototype)"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
OPENTOPO_URL = "https://api.opentopodata.org/v1/srtm30m"


def _overpass(query: str, retries: int = 6) -> dict:
    """POST a query, rotating mirrors and backing off when servers are busy."""
    wait = 5
    last_err = None
    for attempt in range(retries):
        url = OVERPASS_URLS[attempt % len(OVERPASS_URLS)]
        try:
            r = requests.post(url, data={"data": query}, timeout=240,
                              headers={"User-Agent": USER_AGENT})
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                return r.json()
            last_err = f"{url}: HTTP {r.status_code}"
        except requests.RequestException as exc:  # network hiccup, try next mirror
            last_err = f"{url}: {exc}"
        print(f"  Overpass busy ({last_err}); retrying in {wait}s")
        time.sleep(wait)
        wait = min(wait * 2, 60)
    raise RuntimeError(f"Overpass failed after {retries} attempts: {last_err}")


def fetch_osm(cfg: dict, raw_dir: Path) -> None:
    s, w, n, e = cfg["bbox"]
    bbox = f"{s},{w},{n},{e}"
    ref = cfg["road_ref"]

    print(f"[osm] route ways for {ref} in {bbox}")
    route_q = f"""
    [out:json][timeout:200];
    way["highway"]["ref"~"(^|;)\\s*{ref}\\s*(;|$)"]({bbox})->.r;
    .r out body geom;
    node(w.r)->.rn;
    way(bn.rn)["highway"]->.touch;
    (.touch; - .r;)->.joins;
    .joins out body;
    """
    data = _overpass(route_q)
    (raw_dir / "osm_route.json").write_text(json.dumps(data), encoding="utf-8")

    print("[osm] roadside context (villages, schools, bus stops, buildings)")
    ctx_q = f"""
    [out:json][timeout:200];
    way["highway"]["ref"~"(^|;)\\s*{ref}\\s*(;|$)"]({bbox})->.r;
    (
      node["place"~"^(city|town|village|hamlet|suburb|neighbourhood|isolated_dwelling)$"](around.r:600);
      nwr["amenity"~"^(school|college|kindergarten|hospital|clinic|doctors|marketplace|bus_station|place_of_worship|fuel)$"](around.r:200);
      node["highway"="bus_stop"](around.r:60);
      way["landuse"="residential"](around.r:150);
      way["building"](around.r:80);
    );
    out center tags;
    """
    ctx = _overpass(ctx_q)
    (raw_dir / "osm_context.json").write_text(json.dumps(ctx), encoding="utf-8")


def fetch_elevation(points_latlon: list[tuple[float, float]], out_path: Path,
                    batch: int = 100) -> list[float]:
    """Look up SRTM elevations for a list of points (max 100 per request,
    1 request per second as the public API asks)."""
    elev: list[float] = []
    for i in range(0, len(points_latlon), batch):
        chunk = points_latlon[i:i + batch]
        locs = "|".join(f"{la:.6f},{lo:.6f}" for la, lo in chunk)
        for attempt in range(5):
            try:
                r = requests.post(OPENTOPO_URL, data={"locations": locs},
                                  headers={"User-Agent": USER_AGENT}, timeout=60)
                if r.status_code == 200:
                    res = r.json()["results"]
                    elev.extend(float(x["elevation"]) if x["elevation"] is not None
                                else float("nan") for x in res)
                    break
            except requests.RequestException:
                pass
            time.sleep(2 + attempt * 2)
        else:
            raise RuntimeError("Elevation API failed repeatedly")
        print(f"  elevation {min(i + batch, len(points_latlon))}/{len(points_latlon)}")
        time.sleep(1.1)
    out_path.write_text(json.dumps({"source": "SRTM 30m via OpenTopoData",
                                    "points": points_latlon, "elevation_m": elev}),
                        encoding="utf-8")
    return elev
