"""Static figures for the README and pitch deck (PNG, light background)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# status palette (fixed meaning: never reused for series) + neutral inks
SEV = {"critical": "#dc3c3d", "high": "#f18a59", "medium": "#fbb315", "low": "#0aac23"}
SEV_LABEL = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
INK, INK2, GRID, ROAD = "#191919", "#666666", "#e6e6e6", "#9a9a9a"
BLUE, ORANGE = "#257de0", "#f47230"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRID,
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150,
})


def corridor_map(result: dict, out: Path):
    p = result["path"]
    lat, lon, s = np.array(p["lat"]), np.array(p["lon"]), np.array(p["s"]) / 1000
    fcfg = result["corridor"].get("figure", {})
    if "ghat_km" in fcfg:
        ghat = tuple(fcfg["ghat_km"])
    else:  # fall back to the longest descent the audit found
        desc = [h for h in result["hotspots"] if h["kind"] == "descent"]
        best = max(desc, key=lambda h: h["s_end"] - h["s_start"]) if desc else None
        ghat = (best["s_start"] / 1000, best["s_end"] / 1000) if best else (0.0, 0.0)
    ghat_name = fcfg.get("ghat_name", "Longest descent")
    span_w = (lon.max() - lon.min() + 0.21) * np.cos(np.radians(lat.mean()))
    span_h = lat.max() - lat.min() + 0.10
    ratio = span_w / span_h
    fig, ax = plt.subplots(figsize=(6.4, 7.2) if ratio < 1.1 else (8.0, 8.0 / ratio + 1.2))
    ax.plot(lon, lat, color=ROAD, lw=2.2, solid_capstyle="round", zorder=1)
    g = (s >= ghat[0]) & (s <= ghat[1])
    ax.plot(lon[g], lat[g], color=INK, lw=3.2, solid_capstyle="round", zorder=2)
    order = ["low", "medium", "high", "critical"]
    for sev in order:
        hs = [h for h in result["hotspots"] if h["severity"] == sev]
        if not hs:
            continue
        ax.scatter([h["lon"] for h in hs], [h["lat"] for h in hs], s=46 if sev == "critical" else 30,
                   color=SEV[sev], edgecolor="white", linewidth=1.2, zorder=3 + order.index(sev),
                   label=f"{SEV_LABEL[sev]} ({len(hs)})")
    mid = np.argmin(np.abs(s - (ghat[0] + ghat[1]) / 2))
    dx, dy = fcfg.get("label_offset", [0.07, 0.04])
    ax.annotate(f"{ghat_name}\n(km {ghat[0]:.1f} - {ghat[1]:.1f})", xy=(lon[mid], lat[mid]),
                xytext=(lon[mid] + dx, lat[mid] + dy), fontsize=9.5, color=INK,
                arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
    ax.text(lon[0], lat[0] + 0.012, "km 0\n" + fcfg.get("start_label", "start"), ha="center", va="bottom", fontsize=8.5, color=INK2)
    ax.text(lon[-1], lat[-1] - 0.012, f"km {s[-1]:.0f}\n" + fcfg.get("end_label", "end"), ha="center",
            va="top", fontsize=8.5, color=INK2)
    ax.set_aspect(1 / np.cos(np.radians(lat.mean())))
    ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    pad = 0.05
    ax.set_xlim(lon.min() - pad, lon.max() + 0.16)
    ax.set_ylim(min(lat.min(), lat[mid] + dy) - 0.05, max(lat.max(), lat[mid] + dy) + 0.05)
    leg = ax.legend(title="Hotspot severity", loc="upper right", frameon=False, fontsize=9, title_fontsize=9.5)
    leg._legend_box.align = "left"
    ax.set_title(f"{result['corridor']['name']}: {len(result['hotspots'])} hotspots found from open map data",
                 fontsize=11, color=INK, loc="left")
    fig.text(0.01, 0.01, "Road: (c) OpenStreetMap contributors (ODbL). Hotspots: AageMod audit.",
             fontsize=7, color=INK2)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def ghat_profile(result: dict, out: Path, km=(38.0, 52.0)):
    p = result["path"]
    s = np.array(p["s"]) / 1000
    m = (s >= km[0]) & (s <= km[1])
    v_free = result["assumptions"]["desired_speed_kmh"]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.6), sharex=True,
                                 gridspec_kw={"height_ratios": [1, 1.5], "hspace": 0.12})
    if p.get("elev"):
        e = np.array(p["elev"])
        a1.fill_between(s[m], e[m], e[m].min() - 20, color="#e8eef6", lw=0)
        a1.plot(s[m], e[m], color=BLUE, lw=2)
        a1.set_ylabel("Elevation (m)")
        a1.grid(axis="y", color=GRID, lw=0.8)
        a1.set_title("The Kalinga Ghat descent: what the road asks for vs what drivers carry",
                     fontsize=11, color=INK, loc="left")
    adv = np.array(p["advisory"])
    a2.axhline(v_free, color=INK2, lw=1.5, ls=(0, (4, 3)))
    a2.text(km[1], v_free + 2, f"Free speed on straights ({v_free:.0f} km/h)", ha="right", va="bottom",
            fontsize=8.5, color=INK2)
    a2.plot(s[m], adv[m], color=BLUE, lw=2, label="AageMod advisory speed")
    for c in result["curves"]:
        k = c["s0"] / 1000
        if km[0] <= k <= km[1] and c["v_safe"] < v_free:
            sev = {"poor": "critical", "fair": "high", "good": "low"}[c["band"]]
            a2.scatter([k], [c["v_safe"]], s=24, color=SEV[sev], edgecolor="white", lw=0.8, zorder=3)
    for band, lab in (("critical", "Curve safe speed, big drop (> 20 km/h)"),
                      ("high", "Curve safe speed, drop 10-20 km/h"),
                      ("low", "Curve safe speed, drop < 10 km/h")):
        a2.scatter([], [], s=24, color=SEV[band], label=lab)
    a2.set_ylim(0, v_free + 15)
    a2.set_ylabel("Speed (km/h)")
    a2.set_xlabel("Chainage along NH-157 (km, Phulbani side = 0)")
    a2.grid(axis="y", color=GRID, lw=0.8)
    a2.legend(loc="lower left", frameon=False, fontsize=8.5, ncol=2)
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def make_all(result: dict, out_dir: Path):
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    corridor_map(result, fig_dir / "corridor_map.png")
    if result["corridor"]["id"].startswith("nh157"):
        ghat_profile(result, fig_dir / "ghat_profile.png")
