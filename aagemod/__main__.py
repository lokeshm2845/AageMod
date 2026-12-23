"""Command line:

    python -m aagemod fetch  configs/nh157_kalinga_ghat.json   # download + cache open data (needs internet, once)
    python -m aagemod audit  configs/nh157_kalinga_ghat.json   # run the audit offline from the cache
    python -m aagemod validate                                 # accuracy test on synthetic curves
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    ap = argparse.ArgumentParser(prog="aagemod")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download OSM + elevation for a corridor")
    f.add_argument("config")
    a = sub.add_parser("audit", help="run the safety audit from cached data")
    a.add_argument("config")
    a.add_argument("--desired-speed", type=float, default=None,
                   help="override the free-flow speed drivers hold on straights (km/h)")
    sub.add_parser("validate", help="radius accuracy on synthetic roads")
    se = sub.add_parser("sensitivity", help="re-run the audit at 60/70/80 km/h free speed")
    se.add_argument("config")
    args = ap.parse_args(argv)

    if args.cmd == "validate":
        from .validate import write_report
        write_report(ROOT / "results")
        return 0

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = (Path.cwd() / cfg_path)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw_dir = ROOT / "data" / "raw" / cfg["id"]
    raw_dir.mkdir(parents=True, exist_ok=True)

    if args.cmd == "fetch":
        from .fetch import fetch_osm
        from .pipeline import fetch_elevation_for
        fetch_osm(cfg, raw_dir)
        fetch_elevation_for(cfg, raw_dir)
        print(f"cached in {raw_dir}")
        return 0

    if args.cmd == "sensitivity":
        from .pipeline import sensitivity
        sensitivity(cfg, raw_dir, ROOT)
        return 0

    if args.cmd == "audit":
        from .pipeline import run_audit
        if args.desired_speed:
            cfg["desired_speed_kmh"] = args.desired_speed
        run_audit(cfg, raw_dir, ROOT)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
