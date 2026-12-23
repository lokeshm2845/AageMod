# AageMod: the road tells you its safe speed

**Road Safety Hackathon 2027 · Theme 1: Safer Speeds on Rural Roads and Highways**
**Team Vertex Victors:** Parth Bhoi (team leader), Lokesh Magare · SVKM's NMIMS MPSTME, Shirpur

**▶ Try it live: [aagemod.vercel.app](https://aagemod.vercel.app)** · [Demo video](https://aagemod.vercel.app/media/AageMod_Demo_Video.mp4) · [Pitch deck](https://aagemod.vercel.app/media/AageMod_Pitch_Deck.pdf) · [Idea submission](https://aagemod.vercel.app/media/AageMod_Idea_Submission.pdf)

> *"Aage mod hai"* (there's a bend ahead) is painted on a thousand Indian ghat roads, usually after
> someone has died there. AageMod finds those bends, and the village stretches and long descents, **before**
> the crashes do, using only free open map data. It tells the district engineer exactly which low-cost
> fix goes where and what it costs, and it tells the bus driver in Hindi to slow down 300 metres before the bend.

![Hotspots on NH-157](outputs/nh157_kalinga_ghat/figures/corridor_map.png)

---

## 1. Theme and problem

**Theme 1: Safer Speeds on Rural Roads and Highways.** In 2024, rural areas had 70.8% of India's road
deaths and over-speeding was linked to about 70% of crashes (figures from the hackathon brief, MoRTH).

**The exact problem.** On rural highways the road keeps changing what speed is safe (a hairpin after a long
straight, a village the highway runs through, a 9 km descent), but nothing tells the driver in time.
India finds these places only after the deaths: a stretch becomes an official *black spot* only once
it has seen **5 serious crashes or 10 deaths within 500 m over three years** (MoRTH definition). Then it waits
for a survey, a report and a budget.

So the question we set out to answer: *can we find the dangerous places from the road's shape alone, cheaply,
for every kilometre, and act before the body count qualifies them?*

## 2. Solution overview

AageMod has two halves that share one engine.

| | Who uses it | What they get |
|---|---|---|
| **Engineer audit** (web dashboard) | District Road Safety Committee, PWD / NH division engineer, NHAI PIU | Every curve, village stretch, side road and long descent on a corridor, ranked by risk, each with a costed fix package (signs, chevrons, road studs, bar markings) and a downloadable work order |
| **Driver co-pilot** (offline voice alerts) | Bus and truck drivers (OSRTC/MSRTC, private operators), fleet owners | A spoken warning in Hindi + English (Odia draft) early enough to slow at a comfortable 1.5 m/s²: *"आगे तेज़ दाएँ मोड़ है। रफ़्तार 25 करें।"* |

Both run on **OpenStreetMap + NASA SRTM elevation**, so they cost nothing to extend to the next road.

## 3. How it works

```
 OpenStreetMap highway ──┐                ┌─► curves: radius → IRC safe speed ──┐
 OSM side roads, places ─┼─► centreline ──┼─► villages / schools / side roads ──┼─► risk score ─► fix package + cost ─► dashboard, CSV, GeoJSON
 SRTM 30 m elevation ────┘                └─► grade → long descents ───────────┘          │
                                                                                          └─► advisory speed profile ─► co-pilot alerts
```

1. **Centreline.** OSM splits a highway into dozens of pieces; `geometry.chain_ways` joins them into one
   ordered line with chainage (km from the Phulbani end).
2. **Curves.** We simplify the line (Douglas-Peucker, 2.5 m, which strips mapper wobble), compute the
   turning angle at every vertex, group same-direction turns into curves and measure each curve's tightest
   radius over ≥30 m.
3. **Safe speed (physics, not ML).** The Indian Roads Congress designs curves with `V² / 127R = e + f`
   (IRC:73 / IRC:38). We run it backwards with e = 0.07, f = 0.15: a 25 m hairpin carries about 26 km/h,
   a 100 m curve about 53 km/h.
4. **What drivers will actually bring.** Starting from the previous curve, a driver accelerates (0.85 m/s²)
   along the straight up to the free speed (70 km/h). A long straight and then a sharp curve gives a
   big gap. We grade that gap with **Lamm's design-consistency bands**: under 10 km/h good, 10–20 fair, over 20 poor.
5. **Context.** Villages, schools, hospitals, markets and bus stops beside the road (OSM), side-road
   junctions, and long descents from the SRTM profile (≥ 800 m at ≤ −4%, ≥ 60 m drop), where heavy vehicles
   lose their brakes.
6. **Risk score (0–100)** adds the speed gap, radius, grade, descent, a reverse curve nearby and the lack
   of lighting. The weights are transparent and set by us, **not yet calibrated against crashes**; see
   Results.
7. **Fix package.** Every hotspot gets standard IRC devices sized to it: chevron count by curve length
   and advisory speed, road studs every 9 m over the curve ± 60 m, 2 curve signs + advisory plates, bar
   markings for poor curves, and gateway signs, 40 km/h limits, rumble strips and a zebra crossing for villages.
   Costs come from `data/intervention_costs.csv`.
8. **Co-pilot.** An advisory speed profile (cap at each hazard, then a backward pass so braking is never
   harsher than 1.5 m/s²) decides *when* to speak. Nearby bends are merged so the driver hears
   *"3 sharp bends ahead, slow to 30"*, not a stream of beeps.

**Code map**

| File | What it does |
|---|---|
| `aagemod/fetch.py` | Downloads and caches OSM (Overpass) and SRTM (OpenTopoData) |
| `aagemod/geometry.py` | Way chaining, simplification, curvature, curve detection, map-confidence flag |
| `aagemod/speed.py` | IRC safe speed, approach speed, Lamm bands, advisory profile, warning distance |
| `aagemod/pipeline.py` | The audit: zones, scoring, outputs, sensitivity analysis |
| `aagemod/recommend.py` | Hotspot → costed work order |
| `aagemod/validate.py` | Accuracy test on synthetic roads with known radius |
| `aagemod/figures.py` | PNG figures for this README and the deck |
| `web/` | The dashboard + co-pilot (plain HTML/JS, vendored Leaflet, runs from `file://`) |
| `scripts/copilot_headless.py` | Re-runs the co-pilot simulation headless and writes `results/copilot_*.md` |
| `tests/` | 11 pytest tests, including a full offline run of the NH-157 audit |

## 4. Setup and run

Needs Python 3.10+ (tested on 3.13, Windows 11). Everything below runs **offline** from the data cached in `data/raw/`.

```bash
pip install -r requirements.txt

python -m aagemod audit configs/nh157_kalinga_ghat.json      # NH-157 Kalinga Ghat, Odisha (a few seconds)
python -m aagemod audit configs/nh61_malshej_ghat.json       # NH-61 Malshej Ghat, Maharashtra
python -m aagemod validate                                   # radius accuracy on synthetic roads
python -m aagemod sensitivity configs/nh157_kalinga_ghat.json
python -m pytest -q                                          # 11 tests
```

**Open the app:** double-click `web/index.html` (works from `file://`), or serve it:

```bash
python -m http.server 8765 --directory web     # then open http://localhost:8765
```

The background map tiles need internet. The audit data, the hotspots and the co-pilot do not.
In the **Driver co-pilot** tab, pick a vehicle and press **Start drive**. Voice needs a browser with speech
synthesis (Chrome/Edge); a Hindi voice is used if your system has one, otherwise English.

**Audit a new road** (needs internet once): copy a config, set `road_ref` (e.g. `"NH26"`) and `bbox`, then
run the two commands below. The optional `figure` block only sets map labels (end names, which stretch to
highlight); without it the map highlights the longest descent found.

```bash
python -m aagemod fetch  configs/<your_road>.json
python -m aagemod audit  configs/<your_road>.json
```

**Put it online** (optional): `web/` is a static site with no backend. `vercel.json` already points Vercel at
it: import the GitHub repo at vercel.com with default settings. On GitHub Pages, publish the `web/` folder.

**Re-run the co-pilot numbers** (optional): `pip install playwright && python -m playwright install chromium`,
then `python scripts/copilot_headless.py --vehicle bus`.

## 5. Data and components

| Source | Used for | Licence / credit |
|---|---|---|
| **OpenStreetMap** via Overpass API | highway centreline, side roads, places, schools, hospitals, bus stops, buildings | © OpenStreetMap contributors, ODbL 1.0 |
| **NASA SRTM 30 m** via OpenTopoData | elevation profile, grades, descents | Public domain (NASA/USGS); OpenTopoData by Andrew Nisbet |
| **IRC:73, IRC:38, IRC:52** | curve safe-speed equation and design values (e = 0.07, f = 0.15) | Indian Roads Congress |
| **IRC:67, IRC:35, IRC:79, IRC:99, IRC:103, IRC:119** | the signs, markings, delineators, calming, crossings, barriers we recommend | Indian Roads Congress |
| **Lamm et al.** design-consistency criteria | the 10 / 20 km/h good-fair-poor bands | Lamm, Psarianos & Mailaender, *Highway Design and Traffic Safety Engineering Handbook* (1999) |
| **FHWA Proven Safety Countermeasures** | expected effect of chevrons and delineation | US Federal Highway Administration, FHWA-SA-21-035 |
| **WHO** speed and pedestrian survival | village target speed | WHO, *Managing Speed* (2017) |
| **Leaflet 1.9.4** | web map | BSD-2-Clause, vendored in `web/vendor/leaflet` |
| numpy, matplotlib, requests, pytest, Playwright | computation, figures, fetching, tests, headless runs | BSD / PSF / Apache-2.0 |

No trained model and no hardware. The only "component" bought is standard road furniture: see
`data/intervention_costs.csv`. Those unit rates are **our indicative estimates**, not quotes; a district
should replace them with its own Schedule of Rates.

## 6. Results

### NH-157 through Kalinga Ghat (Kandhamal–Ganjam, Odisha), 76.1 km

| | |
|---|---|
| Curves measured | **167** (98 need a speed below 70 km/h; **22** have a > 20 km/h unannounced speed drop) |
| Long descents found | **2** (354 m drop over 5.8 km, and 172 m over 2.8 km). The SRTM profile shows the road losing about 530 m between km 41.5 and 50.5 |
| Hotspots | **104**: 14 critical, 19 high, 64 medium, 7 low (72 curves, 6 villages, 24 side roads, 2 descents) |
| Fix cost, critical + high | **₹65.7 lakh** (indicative) |
| Fix cost, everything medium and above | ₹99 lakh, i.e. **₹1.3 lakh per km** |

**Does it find the right place?** We never told the engine where the ghat is. **11 of its 14 critical hotspots
fall on the ghat descent between km 41.5 and 49.6.** That's the stretch where news reports place the bus
rollovers of 2020, 2021, 2022 and 2025, several of them brake failure at a bend. This is a *face-validity*
check, not an accuracy score: we have no geocoded crash records to test against (see below).

![Kalinga Ghat profile](outputs/nh157_kalinga_ghat/figures/ghat_profile.png)

### How accurate is the curve measurement? (`results/geometry_validation.md`)

We built synthetic roads with known radii, traced them the way an OSM mapper would (vertices every 5–80 m,
0–2 m of wobble) and measured them. The error in **safe speed** (km/h; + means "we said safer than it is"):

| True radius | 10 m spacing, 1 m wobble | 20 m, 1 m | 40 m, 1 m | 80 m, 1 m |
|---|---|---|---|---|
| 25 m (26 km/h) | +3 | +3 | +8 | +9 |
| 40 m (33 km/h) | −2 | −0 | +2 | +11 |
| 60 m (41 km/h) | −3 | −4 | −1 | +14 |
| 100 m (53 km/h) | −5 | −6 | −2 | −1 |

* With the tracing typical of NH-157 (125 of 167 curves have vertex spacing ≤ 0.6 × radius) the safe
  speed is within about **±5 km/h**, and usually errs **low**, which is the safe direction.
* **Where it fails:** a hairpin traced with vertices 80 m apart looks gentler than it is, by up to
  +14 km/h. Those curves are tagged **"low map confidence: confirm on site"** in the dashboard (13 on NH-157).
  Very dense tracing with 2 m wobble invents tight curves on long sweeping bends (false alarms,
  conservative).

### Does the ranking depend on our guesses? (`results/sensitivity_nh157_kalinga_ghat.md`)

We have no measured speeds on NH-157, so we re-ran the audit with free speeds of 60, 70 and 80 km/h.
Hotspot counts change (83 → 104 → 120), but **18–19 of the top-20 hotspots stay the same**. The ranking
is driven by geometry, not by our speed assumption.

### Co-pilot simulation (`results/copilot_*.md`)

Two virtual vehicles drive the same geometry from the top of the ghat. The **no-warning** driver sees a bend
70 m ahead, reacts in 1.5 s and brakes at 3 m/s². The **co-pilot** driver follows the spoken advisory.

| Run | Curves entered above their safe speed (+5 km/h) | Extra driving time |
|---|---|---|
| Bus, Kalinga Ghat → plains (37 km) | no warning **6** · with AageMod **0** (worst: 56 km/h into a 52 m bend safe at 38, 2.2× the design side force) | +3.5 min |
| Truck, same | **5** · **0** | +3.2 min |
| Car, same | **10** · **0** | +1.5 min |
| Bus, Malshej Ghat (scalability run) | **4** · **0** | +2.2 min |

This is a **simulation of two driver models, not a field result**. It shows the warning timing works on real
geometry. It does not show drivers will obey.

![End of the bus run on NH-157: 6 unsafe entries without warning, 0 with AageMod](results/copilot_nh157_bus_trip_end.png)

### Scalability: a second state, zero tuning

The same code with only a new config file audited **NH-61 Malshej Ghat (Maharashtra)**: 56.1 km, 162 curves,
3 long descents, 152 hotspots (14 critical), in about 4 seconds on a laptop, figures included. One state's NH network is roughly 100× this
length, so a full state audit is minutes of computing.

### Known limitations, stated plainly

* **No crash calibration yet.** Risk weights are expert-set. Indian crash data with coordinates (iRAD/eDAR)
  is not public; calibrating against it is pilot step 1.
* **Rural OSM is thin on villages.** Only 6 places are mapped within 2 km of NH-157. Village stretches we
  miss stay missed until a district adds its Census village list to `data/settlements/<corridor>.csv`
  (the hook is built in).
* **Banking is unknown.** We assume the IRC maximum (7%). If a curve is banked less, its real safe speed is
  *lower* than ours.
* **SRTM is coarse.** On a narrow ghat cut, 30 m cells mix hillside and valley, so we smooth grades over
  300 m and use them only for long descents, never for single curves.
* **Night, rain, fog.** The audit treats every stretch as unlit (NH-157 has no `lit=yes` in OSM), so every
  curve package includes night delineation. We have **not** modelled wet-road friction: in rain the real
  safe speed is lower than our advisory. The co-pilot is GPS-based and works the same at night; voice
  alerts need the phone's speaker, and we have not tested them in a real cab.
* **Costs are indicative**, and crash barriers are listed as conditional on a site check.

## 7. Demo and pitch links

* **Live web app:** [aagemod.vercel.app](https://aagemod.vercel.app) (runs in any browser; nothing to install)
* **Source code:** [github.com/lokeshm2845/AageMod](https://github.com/lokeshm2845/AageMod)
* **Demo video (1:58):** [aagemod.vercel.app/media/AageMod_Demo_Video.mp4](https://aagemod.vercel.app/media/AageMod_Demo_Video.mp4)
* **Pitch deck (PDF, 10 slides):** [aagemod.vercel.app/media/AageMod_Pitch_Deck.pdf](https://aagemod.vercel.app/media/AageMod_Pitch_Deck.pdf)
* **Idea submission (PDF, 3 pages):** [aagemod.vercel.app/media/AageMod_Idea_Submission.pdf](https://aagemod.vercel.app/media/AageMod_Idea_Submission.pdf)

## 8. Team: Vertex Victors

Two third-year students at **SVKM's NMIMS Mukesh Patel School of Technology Management & Engineering (MPSTME), Shirpur**.

| Member | Branch, year | Built |
|---|---|---|
| **Parth Bhoi** (team leader) | Computer Science, 3rd year | Problem framing and evidence, the curve-geometry and safe-speed engine, risk scoring, validation and sensitivity tests, pitch |
| **Lokesh Magare** | Computer Engineering, 3rd year | Engineer dashboard and driver co-pilot (web app, voice alerts, simulator), fix-package and costing module, figures and design, demo video |

*Built for the Road Safety Innovation Challenge and Hackathon 2027. Code under the MIT licence (see `LICENSE`);
map data © OpenStreetMap contributors (ODbL).*
