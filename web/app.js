/* AageMod web app: engineer audit + driver co-pilot simulator.
   Works from file:// with no server; data comes from data/<corridor>.js
   written by `python -m aagemod audit <config>`. */
(function () {
  "use strict";

  const SEV = { critical: "#dc3c3d", high: "#f18a59", medium: "#fbb315", low: "#0aac23" };
  const SEV_ORDER = ["critical", "high", "medium", "low"];
  const SEV_LABEL = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
  const KIND_LABEL = { curve: "Curves", habitation: "Villages", side_road: "Side roads", descent: "Descents" };
  const KIND_ICON = { curve: "↪", habitation: "⌂", side_road: "⊣", descent: "⤓" };
  const VEHICLES = { bus: { v: 60, heavy: true, name: "bus" }, truck: { v: 55, heavy: true, name: "truck" }, car: { v: 70, heavy: false, name: "car" } };
  const E_PLUS_F = 0.22; // superelevation + side friction (IRC), same as the Python engine

  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const fmtKm = (s) => (s / 1000).toFixed(2);
  const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");
  const lakh = (n) => n >= 1e7 ? "₹" + (n / 1e7).toFixed(2) + " cr" : "₹" + (n / 1e5).toFixed(1) + " lakh";
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // ------------------------------------------------------------------ loading
  const ids = window.AAGEMOD_CORRIDORS || [];
  let pending = ids.length;
  if (!pending) { document.body.innerHTML = "<p style='padding:20px'>No audit data found. Run <code>python -m aagemod audit configs/nh157_kalinga_ghat.json</code> first.</p>"; return; }
  ids.forEach((id) => {
    const s = document.createElement("script");
    s.src = "data/" + id + ".js";
    s.onload = s.onerror = () => { if (--pending === 0) boot(); };
    document.head.appendChild(s);
  });

  let D = null;            // current corridor result
  let auditMap, pilotMap, routeLayer, hotLayer, pilotLayer;
  let selected = null;
  const sevOn = { critical: true, high: true, medium: true, low: false };
  const kindOn = { curve: true, habitation: true, side_road: true, descent: true };

  function boot() {
    const sel = $("corridor");
    ids.filter((id) => window.AAGEMOD && window.AAGEMOD[id]).forEach((id) => {
      const o = el("option"); o.value = id; o.textContent = window.AAGEMOD[id].corridor.name; sel.appendChild(o);
    });
    sel.onchange = () => loadCorridor(sel.value);
    document.querySelectorAll(".tab").forEach((t) => t.onclick = () => showView(t.dataset.view));
    $("exportBtn").onclick = exportCSV;
    auditMap = L.map("auditMap", { zoomControl: true, preferCanvas: true });
    tiles().addTo(auditMap);
    addLegend(auditMap);
    pilotMap = L.map("pilotMap", { zoomControl: false, attributionControl: true });
    tiles().addTo(pilotMap);
    window.addEventListener("resize", () => drawProfile());
    initPilotControls();
    loadCorridor(sel.value || ids[0]);
    if (location.hash === "#copilot") showView("copilot");
  }

  function tiles() {
    return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18, attribution: "&copy; OpenStreetMap contributors (ODbL)",
    });
  }

  function showView(v) {
    document.querySelectorAll(".tab").forEach((t) => t.setAttribute("aria-selected", t.dataset.view === v));
    document.querySelectorAll(".view").forEach((m) => m.classList.toggle("active", m.id === v));
    setTimeout(() => { auditMap.invalidateSize(); pilotMap.invalidateSize(); drawProfile(); }, 30);
    if (v === "copilot" && !sim.running) resetSim();
  }

  // --------------------------------------------------------------- geometry
  function idxAt(s) {
    const a = D.path.s; let lo = 0, hi = a.length - 1;
    if (s <= a[0]) return 0; if (s >= a[hi]) return hi - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (a[m] <= s) lo = m; else hi = m; }
    return lo;
  }
  function at(arr, s) {
    const i = idxAt(s), a = D.path.s, t = (s - a[i]) / Math.max(a[i + 1] - a[i], 1e-9);
    return arr[i] + (arr[i + 1] - arr[i]) * Math.min(Math.max(t, 0), 1);
  }
  const latlngAt = (s) => [at(D.path.lat, s), at(D.path.lon, s)];
  function segment(s0, s1) {
    const out = [latlngAt(s0)]; const a = D.path.s;
    for (let i = idxAt(s0) + 1; i < a.length && a[i] < s1; i++) out.push([D.path.lat[i], D.path.lon[i]]);
    out.push(latlngAt(s1)); return out;
  }

  // ============================================================ AUDIT VIEW
  function loadCorridor(id) {
    D = window.AAGEMOD[id];
    selected = null;
    if (routeLayer) routeLayer.remove();
    const line = D.path.lat.map((la, i) => [la, D.path.lon[i]]);
    routeLayer = L.polyline(line, { color: "#5f6b7a", weight: 4, opacity: .75 }).addTo(auditMap);
    auditMap.fitBounds(routeLayer.getBounds(), { padding: [30, 30] });
    renderKPIs(); renderChips(); renderHotspots(); renderList(); closeDetail(); drawProfile();
    $("footNote").textContent = "Data: OpenStreetMap (ODbL), SRTM · " + D.summary.length_km + " km";
    buildPilot();
  }

  function renderKPIs() {
    const S = D.summary, k = $("kpis"); k.innerHTML = "";
    const ch = S.hotspots_by_severity.critical + S.hotspots_by_severity.high;
    [[S.length_km + " km", "corridor audited"],
     [S.curves_found, "curves measured"],
     [ch, "critical + high hotspots"],
     [S.curves_poor, "curves with a > 20 km/h speed drop"],
     [lakh(S.fix_cost_inr_critical_and_high), "to fix critical + high"],
     [lakh(S.fix_cost_inr_per_km).replace(" lakh", " L") + "/km", "all medium+ fixes"]]
      .forEach(([v, l]) => { const d = el("div", "kpi"); d.innerHTML = `<div class="v">${v}</div><div class="l">${l}</div>`; k.appendChild(d); });
  }

  function renderChips() {
    const a = $("sevChips"), b = $("kindChips"); a.innerHTML = b.innerHTML = "";
    SEV_ORDER.forEach((s) => {
      const n = D.hotspots.filter((h) => h.severity === s).length;
      const c = el("button", "chip", `<span class="dot" style="background:${SEV[s]}"></span>${SEV_LABEL[s]} <b>${n}</b>`);
      c.setAttribute("aria-pressed", sevOn[s]); c.onclick = () => { sevOn[s] = !sevOn[s]; renderChips(); renderHotspots(); renderList(); };
      a.appendChild(c);
    });
    Object.keys(KIND_LABEL).forEach((k) => {
      const n = D.hotspots.filter((h) => h.kind === k).length;
      const c = el("button", "chip", `${KIND_ICON[k]} ${KIND_LABEL[k]} <b>${n}</b>`);
      c.setAttribute("aria-pressed", kindOn[k]); c.onclick = () => { kindOn[k] = !kindOn[k]; renderChips(); renderHotspots(); renderList(); };
      b.appendChild(c);
    });
  }

  const visible = () => D.hotspots.filter((h) => sevOn[h.severity] && kindOn[h.kind]);

  function renderHotspots() {
    if (hotLayer) hotLayer.remove();
    hotLayer = L.layerGroup().addTo(auditMap);
    const vis = visible().slice().sort((a, b) => SEV_ORDER.indexOf(b.severity) - SEV_ORDER.indexOf(a.severity));
    vis.forEach((h) => {
      if (h.kind === "descent") {
        L.polyline(segment(h.s_start, h.s_end), { color: SEV[h.severity], weight: 16, opacity: .22, lineCap: "butt" }).addTo(hotLayer).on("click", () => select(h, true));
        return;
      }
      L.polyline(segment(h.s_start, h.s_end), { color: SEV[h.severity], weight: 7, opacity: .95 }).addTo(hotLayer);
      const r = { critical: 8, high: 7, medium: 5.5, low: 4.5 }[h.severity];
      L.circleMarker([h.lat, h.lon], { radius: r, color: "#fff", weight: 2, fillColor: SEV[h.severity], fillOpacity: 1 })
        .bindTooltip(`#${h.rank} ${esc(h.title)} · km ${h.km}`, { direction: "top" })
        .on("click", () => select(h, true)).addTo(hotLayer);
    });
  }

  function addLegend(map) {
    const c = L.control({ position: "bottomleft" });
    c.onAdd = () => {
      const d = el("div", "map-legend");
      d.innerHTML = SEV_ORDER.map((s) => `<div><span class="dot" style="background:${SEV[s]}"></span> ${SEV_LABEL[s]}</div>`).join("") +
        `<div style="margin-top:4px;color:#666">Wide band = long descent</div>`;
      return d;
    };
    c.addTo(map);
  }

  function renderList() {
    const L_ = $("list"); L_.innerHTML = "";
    const vis = visible();
    if (!vis.length) { L_.innerHTML = "<p style='padding:16px;color:#888'>No hotspots match these filters.</p>"; return; }
    vis.forEach((h) => {
      const it = el("div", "item" + (selected === h ? " sel" : ""));
      it.innerHTML = `<div class="rank">#${h.rank}</div>
        <div><div class="t">${KIND_ICON[h.kind]} ${esc(h.title)}</div>
        <div class="m"><span class="sev" style="color:${h.severity === "medium" ? "#8a5a00" : SEV[h.severity]}"><span class="dot" style="background:${SEV[h.severity]}"></span>${SEV_LABEL[h.severity]} ${h.score}</span>
        <span>km ${h.km}</span>${h.advisory_kmh ? `<span>advise ${h.advisory_kmh} km/h</span>` : ""}</div></div>
        <div class="cost">${lakh(h.fix.cost_inr)}<small>fix</small></div>`;
      it.onclick = () => select(h, true);
      h._el = it;
      L_.appendChild(it);
    });
  }

  function why(h) {
    const f = h.facts;
    if (h.kind === "curve") {
      return `This ${esc(h.title.toLowerCase())} has a tightest radius of about <b>${Math.round(f.radius_m)} m</b>. Using the IRC curve formula
        (V² = 127·R·(e+f)), it can carry about <b>${h.safe_kmh} km/h</b>. Coming off the road before it, a driver can be doing about
        <b>${h.approach_kmh} km/h</b>: a drop of <b>${Math.round(f.speed_drop_kmh)} km/h</b> they get no warning about
        (${f.consistency === "poor" ? "Lamm's “poor” band, above 20 km/h" : f.consistency === "fair" ? "Lamm's “fair” band, 10 to 20 km/h" : "within 10 km/h"}).
        ${Math.abs(f.grade_pct) >= 4 ? `It sits on a <b>${Math.abs(f.grade_pct).toFixed(1)}% downgrade</b>, so heavy vehicles arrive heavier on the brakes.` : ""}
        ${f.reverse_curve_nearby ? "A curve the other way follows within 100 m." : ""}
        ${f.map_confidence === "low" ? `<br><b>Check on site:</b> the map is traced coarsely here (${Math.round(f.vertex_gap_m)} m between points), so the radius may be tighter or gentler.` : ""}`;
    }
    if (h.kind === "habitation") {
      return `The highway runs <b>${f.length_m} m</b> through a built-up stretch (${f.evidence.join(", ")} in OpenStreetMap) with
        ${f.side_roads} side road${f.side_roads === 1 ? "" : "s"}. Nothing in the road's shape slows traffic, so vehicles pass at
        about <b>${h.approach_kmh} km/h</b>. WHO: a pedestrian hit at 30 km/h usually survives; at 50 km/h, death becomes far more likely.
        Target: <b>${h.advisory_kmh} km/h</b>${f.school ? ", with a school nearby" : ""}.`;
    }
    if (h.kind === "side_road") {
      return `A ${esc(f.road_class)} road joins NH traffic arriving at about <b>${h.approach_kmh} km/h</b>. Two-wheelers and tractors pulling out
        here need warning signs, a STOP line and visible studs at night.`;
    }
    return `The road drops <b>${f.drop_m} m over ${(f.length_m / 1000).toFixed(1)} km</b> (average ${Math.abs(f.avg_grade_pct)}%).
      Buses and trucks that ride their brakes all the way down overheat them, and brake failure at a bend is the cause reported in several
      Kalinga Ghat bus crashes. ${f.risky_curves_on_descent} risky curves lie on this descent.`;
  }

  function select(h, fly) {
    selected = h;
    document.querySelectorAll(".item.sel").forEach((e) => e.classList.remove("sel"));
    if (h._el) { h._el.classList.add("sel"); h._el.scrollIntoView({ block: "nearest" }); }
    if (fly) auditMap.flyToBounds(L.latLngBounds(segment(h.s_start - 150, h.s_end + 150)), { maxZoom: 16, duration: .6 });
    const d = $("detail"); d.classList.add("open");
    const f = h.facts;
    const facts = [];
    if (h.kind === "curve") facts.push([Math.round(f.radius_m) + " m", "tightest radius"], [h.safe_kmh + " km/h", "safe speed"], [h.approach_kmh + " km/h", "likely approach"], [f.deflection_deg + "°", "turn angle"], [f.grade_pct + "%", "grade"], [f.map_confidence, "map confidence"]);
    if (h.kind === "habitation") facts.push([f.length_m + " m", "built-up length"], [h.approach_kmh + " km/h", "likely speed"], [h.advisory_kmh + " km/h", "target"]);
    if (h.kind === "side_road") facts.push([f.road_class, "joining road"], [h.approach_kmh + " km/h", "NH speed"], [h.advisory_kmh + " km/h", "target"]);
    if (h.kind === "descent") facts.push([f.drop_m + " m", "height lost"], [(f.length_m / 1000).toFixed(1) + " km", "length"], [Math.abs(f.avg_grade_pct) + "%", "avg grade"]);
    const rows = h.fix.items.map((i) => `<tr><td>${esc(i.item)}</td><td class="n">${i.qty}</td><td class="n">${inr(i.cost_inr)}</td></tr>`).join("");
    const cond = h.fix.conditional.map((i) => `<tr style="color:#777"><td>If site check confirms: ${esc(i.item)}</td><td class="n">${i.qty} ${esc(i.unit)}</td><td class="n">${inr(i.cost_inr)}</td></tr>`).join("");
    d.innerHTML = `
      <div class="row" style="justify-content:space-between"><span class="sev" style="color:${h.severity === "medium" ? "#8a5a00" : SEV[h.severity]}"><span class="dot" style="background:${SEV[h.severity]}"></span>${SEV_LABEL[h.severity]} · score ${h.score} · rank #${h.rank}</span>
      <button class="btn ghost" id="closeDet" aria-label="Close">✕</button></div>
      <h3>${KIND_ICON[h.kind]} ${esc(h.title)}</h3>
      <div style="font-size:12.5px;color:#666">km ${fmtKm(h.s_start)} to ${fmtKm(h.s_end)} · ${h.lat.toFixed(5)}, ${h.lon.toFixed(5)}</div>
      <div class="facts">${facts.map(([b, s]) => `<div class="fact"><b>${esc(b)}</b><span>${s}</span></div>`).join("")}</div>
      <p class="why">${why(h)}</p>
      <b style="font-size:13px">Low-cost fix package</b>
      <table class="fix"><tr><th>Item</th><th class="n">Qty</th><th class="n">Cost</th></tr>${rows}
      <tr class="total"><td>Total (indicative)</td><td></td><td class="n">${inr(h.fix.cost_inr)}</td></tr>${cond}</table>
      <ul class="notes">${h.fix.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
      <div class="row" style="margin-top:10px"><button class="btn amber" id="driveIt">Drive through it in co-pilot</button>
      <a class="btn ghost" style="text-decoration:none" target="_blank" rel="noopener" href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${h.lat},${h.lon}">Street View</a></div>`;
    $("closeDet").onclick = closeDetail;
    $("driveIt").onclick = () => {
      const v = String(Math.max(0, Math.round((h.s_start - 1500) / 100) * 100)), sel = $("startAt");
      if (![...sel.options].some((o) => o.value === v)) {
        const o = el("option"); o.value = v; o.textContent = `1.5 km before hotspot #${h.rank} (km ${(+v / 1000).toFixed(1)})`; sel.appendChild(o);
      }
      sel.value = v; showView("copilot"); resetSim();
    };
    drawProfile();
  }
  function closeDetail() { $("detail").classList.remove("open"); selected = null; document.querySelectorAll(".item.sel").forEach((e) => e.classList.remove("sel")); drawProfile(); }

  // ------------------------------------------------------------ profile chart
  function drawProfile() {
    if (!D) return;
    const svg = $("profile"); const W = svg.clientWidth || 800, H = 190;
    const p = D.path, n = p.s.length;
    let s0 = 0, s1 = p.s[n - 1];
    if (selected) { s0 = Math.max(0, selected.s_start - 2500); s1 = Math.min(p.s[n - 1], selected.s_end + 2500); }
    $("profileTitle").textContent = selected ? `Profile around #${selected.rank} (km ${fmtKm(s0)} to ${fmtKm(s1)})` : "Speed and elevation profile, whole corridor";
    const m = { l: 46, r: 14 }, eTop = 4, eH = 52, sTop = eTop + eH + 16, sH = H - sTop - 20;
    const X = (s) => m.l + (s - s0) / (s1 - s0) * (W - m.l - m.r);
    const vmax = D.assumptions.desired_speed_kmh + 10;
    const YS = (v) => sTop + sH - v / vmax * sH;
    const i0 = Math.max(0, idxAt(s0)), i1 = Math.min(n - 1, idxAt(s1) + 1);
    const step = Math.max(1, Math.floor((i1 - i0) / 900));
    let out = "";
    if (selected) out += `<rect x="${X(selected.s_start)}" y="${eTop}" width="${Math.max(2, X(selected.s_end) - X(selected.s_start))}" height="${H - 24}" fill="#fff0c2"/>`;
    if (p.elev) {
      let emin = Infinity, emax = -Infinity;
      for (let i = i0; i <= i1; i++) { emin = Math.min(emin, p.elev[i]); emax = Math.max(emax, p.elev[i]); }
      const pad = Math.max(5, (emax - emin) * .04); emin = Math.max(0, emin - pad); emax += pad;
      const YE = (e) => eTop + eH - (e - emin) / (emax - emin) * eH;
      let d = `M${X(p.s[i0])},${eTop + eH}`;
      for (let i = i0; i <= i1; i += step) d += `L${X(p.s[i]).toFixed(1)},${YE(p.elev[i]).toFixed(1)}`;
      d += `L${X(p.s[i1])},${eTop + eH}Z`;
      out += `<path d="${d}" fill="#cce3fd" stroke="#84b9f3" stroke-width="1"/>`;
      out += `<text x="${m.l - 6}" y="${eTop + 10}" text-anchor="end">${Math.round(emax)} m</text><text x="${m.l - 6}" y="${eTop + eH}" text-anchor="end">${Math.round(emin)} m</text>`;
    }
    [0, 20, 40, 60].filter((v) => v < vmax).forEach((v) => {
      out += `<line x1="${m.l}" x2="${W - m.r}" y1="${YS(v)}" y2="${YS(v)}" stroke="#eee"/><text x="${m.l - 6}" y="${YS(v) + 3}" text-anchor="end">${v}</text>`;
    });
    const vf = D.assumptions.desired_speed_kmh;
    out += `<line x1="${m.l}" x2="${W - m.r}" y1="${YS(vf)}" y2="${YS(vf)}" stroke="#8a8a8a" stroke-dasharray="5 4" stroke-width="1.5"/>`;
    let d2 = "";
    for (let i = i0; i <= i1; i += step) d2 += (d2 ? "L" : "M") + X(p.s[i]).toFixed(1) + "," + YS(p.advisory[i]).toFixed(1);
    out += `<path d="${d2}" fill="none" stroke="#257de0" stroke-width="2" stroke-linejoin="round"/>`;
    D.hotspots.filter((h) => h.kind === "curve" && h.s_start >= s0 && h.s_start <= s1 && sevOn[h.severity]).forEach((h) => {
      out += `<circle cx="${X((h.s_start + h.s_end) / 2)}" cy="${YS(h.safe_kmh)}" r="3.5" fill="${SEV[h.severity]}" stroke="#fff" stroke-width="1"/>`;
    });
    const span = (s1 - s0) / 1000, tick = span > 40 ? 10 : span > 15 ? 5 : span > 6 ? 1 : .5;
    for (let k = Math.ceil(s0 / 1000 / tick) * tick; k <= s1 / 1000; k += tick)
      out += `<text x="${X(k * 1000)}" y="${H - 4}" text-anchor="middle">${+k.toFixed(1)} km</text>`;
    out += `<text x="8" y="${sTop + sH / 2}" transform="rotate(-90 8 ${sTop + sH / 2})" text-anchor="middle">km/h</text>`;
    out += `<line id="hov" x1="0" x2="0" y1="${eTop}" y2="${H - 20}" stroke="#10213a" stroke-width="1" visibility="hidden"/>`;
    out += `<rect id="hit" x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent"/>`;
    svg.innerHTML = out;
    const hit = svg.querySelector("#hit"), hov = svg.querySelector("#hov"), tip = $("tip");
    hit.onmousemove = (ev) => {
      const r = svg.getBoundingClientRect(); const x = ev.clientX - r.left;
      const s = s0 + (x - m.l) / (W - m.l - m.r) * (s1 - s0);
      hov.setAttribute("x1", x); hov.setAttribute("x2", x); hov.setAttribute("visibility", "visible");
      const e = p.elev ? Math.round(at(p.elev, s)) + " m · grade " + at(p.grade, s).toFixed(1) + "%" : "";
      tip.style.display = "block"; tip.style.left = Math.min(x + 26, W - 170) + "px"; tip.style.top = "26px";
      tip.innerHTML = `km ${fmtKm(s)}<br>Advisory ${Math.round(at(p.advisory, s))} km/h<br>${e}`;
    };
    hit.onmouseleave = () => { hov.setAttribute("visibility", "hidden"); tip.style.display = "none"; };
  }

  function exportCSV() {
    const rows = [["rank", "id", "severity", "score", "type", "title", "km_start", "km_end", "lat", "lon", "advisory_kmh", "item", "qty", "unit_cost_inr", "cost_inr"]];
    visible().forEach((h) => h.fix.items.forEach((i) => rows.push([h.rank, h.id, h.severity, h.score, h.kind, h.title, fmtKm(h.s_start), fmtKm(h.s_end), h.lat.toFixed(6), h.lon.toFixed(6), h.advisory_kmh || "", i.item, i.qty, i.unit_cost_inr, i.cost_inr])));
    const csv = rows.map((r) => r.map((c) => /[",\n]/.test(String(c)) ? '"' + String(c).replace(/"/g, '""') + '"' : c).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = `aagemod_work_order_${D.corridor.id}.csv`; a.click();
  }

  // ========================================================== CO-PILOT VIEW
  const sim = { running: false, raf: 0 };
  let P = null; // pilot model for current corridor + vehicle

  function initPilotControls() {
    $("startBtn").onclick = () => { if (sim.running) pauseSim(); else startSim(); };
    $("resetBtn").onclick = resetSim;
    $("vehicle").onchange = () => { buildPilot(); resetSim(); };
    $("startAt").onchange = resetSim;
  }

  function buildPilot() {
    if (!D) return;
    const veh = VEHICLES[$("vehicle").value];
    const vdes = veh.v;
    const curves = D.curves.filter((c) => c.v_safe < vdes - 2).map((c) => ({
      s0: c.s0, s1: c.s1, R: c.R, safe: c.v_safe, adv: Math.min(vdes, 5 * Math.floor(c.v_safe / 5)), dir: c.dir, band: c.band,
    }));
    const villages = D.hotspots.filter((h) => h.kind === "habitation").map((h) => ({ s0: h.s_start, s1: h.s_end, adv: Math.min(vdes, h.advisory_kmh), title: h.title }));
    const descents = D.hotspots.filter((h) => h.kind === "descent" && h.facts.downhill === "towards end")
      .map((h) => ({ s0: h.s_start, s1: h.s_end, km: h.facts.length_m / 1000, drop: h.facts.drop_m }));
    // advisory profile for this vehicle (same maths as aagemod/speed.py)
    const s = D.path.s, n = s.length, v = new Float64Array(n).fill(vdes / 3.6);
    // widen each cap by one 10 m grid step so a zone that starts between two samples is already capped before it
    const cap = (a, b, k) => { for (let i = Math.max(0, idxAt(a) - 1); i < n && s[i] <= b + 10; i++) if (s[i] >= a - 10) v[i] = Math.min(v[i], k / 3.6); };
    curves.forEach((c) => cap(c.s0, c.s1, c.adv));
    villages.forEach((z) => cap(z.s0, z.s1, z.adv));
    if (veh.heavy) descents.forEach((d) => cap(d.s0, d.s1, 40));
    for (let i = n - 2; i >= 0; i--) v[i] = Math.min(v[i], Math.sqrt(v[i + 1] ** 2 + 2 * 1.5 * (s[i + 1] - s[i])));
    for (let i = 1; i < n; i++) v[i] = Math.min(v[i], Math.sqrt(v[i - 1] ** 2 + 2 * 0.85 * (s[i] - s[i - 1])));
    // spoken alerts
    const warnDist = (vk, tk) => { const a = vk / 3.6, b = tk / 3.6; return a <= b ? 0 : a * 2.5 + (a * a - b * b) / (2 * 1.5); };
    const alerts = [];
    if (veh.heavy || true) descents.forEach((d) => alerts.push({ s: d.s0 - 400, type: "descent", at: d.s0, d }));
    curves.filter((c) => c.band !== "good" || c.adv <= vdes - 20).forEach((c) => alerts.push({ s: c.s0 - warnDist(vdes, c.adv) - 40, type: "curve", at: c.s0, c, n: 1, minAdv: c.adv }));
    villages.forEach((z) => alerts.push({ s: z.s0 - warnDist(vdes, z.adv) - 60, type: "village", at: z.s0, z }));
    alerts.sort((a, b) => a.s - b.s);
    const merged = [];
    alerts.forEach((a) => {
      const last = merged[merged.length - 1];
      if (last && a.type === "curve" && last.type === "curve" && a.s - last.s < 260) { last.n++; last.minAdv = Math.min(last.minAdv, a.c.adv); return; }
      merged.push(a);
    });
    P = { veh, vdes, curves, villages, descents, prof: v, alerts: merged };
    // start options
    const sel = $("startAt"), keep = sel.value; sel.innerHTML = "";
    const opt = (val, txt) => { const o = el("option"); o.value = String(val); o.textContent = txt; sel.appendChild(o); };
    const crit = D.hotspots.filter((h) => h.severity === "critical").map((h) => h.s_start).sort((a, b) => a - b);
    let best = 0, bestN = 0;
    crit.forEach((x) => { const k = crit.filter((y) => y >= x && y <= x + 8000).length; if (k > bestN) { bestN = k; best = x; } });
    const hot = Math.max(0, Math.round((best - 2500) / 100) * 100);
    opt(hot, D.corridor.id.startsWith("nh157") ? `Top of Kalinga Ghat (km ${(hot / 1000).toFixed(1)})` : `Most dangerous stretch (km ${(hot / 1000).toFixed(1)})`);
    opt(0, "Start of corridor (km 0)");
    if (keep && ![...sel.options].some((o) => o.value === keep)) opt(keep, `km ${(keep / 1000).toFixed(1)}`);
    if (keep) sel.value = keep;
    // map
    if (pilotLayer) pilotLayer.remove();
    pilotLayer = L.layerGroup().addTo(pilotMap);
    L.polyline(D.path.lat.map((la, i) => [la, D.path.lon[i]]), { color: "#9fb4d6", weight: 5, opacity: .8 }).addTo(pilotLayer);
    P.curves.filter((c) => c.band === "poor").forEach((c) => L.polyline(segment(c.s0, c.s1), { color: "#dc3c3d", weight: 8 }).addTo(pilotLayer));
    P.villages.forEach((z) => L.polyline(segment(z.s0, z.s1), { color: "#fbb315", weight: 8, opacity: .9 }).addTo(pilotLayer));
  }

  function vehIcon(color, label) {
    return L.divIcon({ className: "veh-icon", iconSize: [26, 26], iconAnchor: [13, 13],
      html: `<svg width="26" height="26" viewBox="0 0 26 26"><circle cx="13" cy="13" r="10" fill="${color}" stroke="#fff" stroke-width="3"/><text x="13" y="17" text-anchor="middle" font-size="11" font-weight="700" fill="#10213a">${label}</text></svg>` });
  }

  function resetSim() {
    pauseSim();
    if (!P) buildPilot();
    const s0 = +($("startAt").value || 0);
    sim.A = { s: s0, v: P.vdes, mode: "cruise", t: 0, t2: 0, curve: null, last: s0 };
    sim.B = { s: s0, v: at(P.prof, s0) * 3.6, last: s0, t: 0 };
    sim.overA = 0; sim.overB = 0; sim.alertIdx = P.alerts.findIndex((a) => a.s >= s0); if (sim.alertIdx < 0) sim.alertIdx = P.alerts.length;
    sim.endS = D.path.s[D.path.s.length - 1];
    sim.camT = 0; sim.lastAlert = null;
    $("log").innerHTML = "";
    $("scoreA").textContent = "0"; $("scoreB").textContent = "0";
    setAlert(null);
    if (sim.mA) sim.mA.remove(); if (sim.mB) sim.mB.remove();
    sim.mA = L.marker(latlngAt(sim.A.s), { icon: vehIcon("#ff7b7c", "A") }).addTo(pilotMap);
    sim.mB = L.marker(latlngAt(sim.B.s), { icon: vehIcon("#f2a600", "B") }).addTo(pilotMap);
    pilotMap.setView(latlngAt(s0), 15, { animate: false });
    $("startBtn").textContent = "Start drive";
    hud();
  }

  function startSim() {
    if (sim.B.s >= sim.endS - 5) resetSim();
    sim.running = true; $("startBtn").textContent = "Pause";
    let prev = performance.now();
    const loop = (now) => {
      if (!sim.running) return;
      const dt = Math.min(0.5, (now - prev) / 1000) * +$("simSpeed").value; prev = now;
      for (let t = 0; t < dt; t += 0.05) step(Math.min(0.05, dt - t));
      hud();
      if (sim.B.s >= sim.endS - 5 && sim.A.s >= sim.endS - 5) { finish(); return; }
      sim.raf = requestAnimationFrame(loop);
    };
    sim.raf = requestAnimationFrame(loop);
  }
  function pauseSim() { sim.running = false; cancelAnimationFrame(sim.raf); $("startBtn").textContent = "Resume"; }

  function step(dt) {
    const A = sim.A, B = sim.B;
    // ---- B: follows the AageMod advisory profile
    if (B.s < sim.endS) {
      const target = at(P.prof, B.s) * 3.6;
      if (B.v > target) B.v = Math.max(target, B.v - 2.0 * 3.6 * dt);
      else B.v = Math.min(target, B.v + 0.85 * 3.6 * dt);
      B.last = B.s; B.s = Math.min(sim.endS, B.s + B.v / 3.6 * dt); B.t += dt;
      crossings(B, "B");
      while (sim.alertIdx < P.alerts.length && P.alerts[sim.alertIdx].s <= B.s) fire(P.alerts[sim.alertIdx++]);
    }
    // ---- A: no warning; sees a curve only 70 m ahead
    if (A.s < sim.endS) {
      const ahead = P.curves.find((c) => c.s1 > A.s && c.safe < A.v - 2);
      const inCurve = P.curves.find((c) => c.s0 <= A.s && A.s <= c.s1);
      if (A.mode === "cruise" && ahead && ahead.s0 - A.s <= 70 && ahead.s0 > A.s) { A.mode = "react"; A.t = 1.5; A.curve = ahead; }
      if (A.mode === "react") { A.t -= dt; if (A.t <= 0) A.mode = "brake"; }
      if (A.mode === "brake") {
        A.v = Math.max(A.curve.safe, A.v - 3 * 3.6 * dt);
        if (A.v <= A.curve.safe + .01 || A.s > A.curve.s1) A.mode = "hold";
      }
      if (A.mode === "hold" && A.s > A.curve.s1) A.mode = "cruise";
      if (A.mode === "cruise" && !inCurve) A.v = Math.min(P.vdes, A.v + 0.85 * 3.6 * dt);
      A.last = A.s; A.s = Math.min(sim.endS, A.s + A.v / 3.6 * dt); A.t2 += dt;
      crossings(A, "A");
    }
  }

  function crossings(V, who) {
    P.curves.forEach((c) => {
      if (V.last < c.s0 && V.s >= c.s0) {
        const over = V.v - c.safe;
        if (over > 5) {
          const ratio = (V.v / c.safe) ** 2;
          if (who === "A") sim.overA++; else sim.overB++;
          if (who === "A")
            log(`km ${fmtKm(c.s0)}: no-warning ${P.veh.name} enters a ${Math.round(c.R)} m ${c.dir} bend at <b>${Math.round(V.v)} km/h</b>; it is safe at ${c.safe}. Side force is ${ratio.toFixed(1)}× the design limit.`, "bad");
          if (who === "B") log(`km ${fmtKm(c.s0)}: co-pilot ${P.veh.name} enters at ${Math.round(V.v)} km/h (safe ${c.safe}).`, "ai");
        }
      }
    });
  }

  const T = {
    left: { en: "left", hi: "बाएँ", or: "ବାମ" }, right: { en: "right", hi: "दाएँ", or: "ଡାହାଣ" },
  };
  function fire(a) {
    let en, hi, or, sign;
    if (a.type === "curve") {
      const d = T[a.c.dir];
      sign = a.minAdv;
      if (a.n > 1) {
        en = `${a.n} sharp bends ahead. Slow to ${a.minAdv}.`;
        hi = `आगे ${a.n} तेज़ मोड़ हैं। रफ़्तार ${a.minAdv} करें।`;
        or = `ଆଗରେ ${a.n}ଟି ତୀକ୍ଷ୍ଣ ମୋଡ଼। ଗତି ${a.minAdv} କରନ୍ତୁ।`;
      } else {
        en = `Sharp ${d.en} bend ahead. Slow to ${a.minAdv}.`;
        hi = `आगे तेज़ ${d.hi} मोड़ है। रफ़्तार ${a.minAdv} करें।`;
        or = `ଆଗରେ ତୀକ୍ଷ୍ଣ ${d.or} ମୋଡ଼। ଗତି ${a.minAdv} କରନ୍ତୁ।`;
      }
    } else if (a.type === "village") {
      sign = a.z.adv;
      en = `Village ahead. Keep below ${a.z.adv}.`;
      hi = `आगे गाँव है। ${a.z.adv} से कम रफ़्तार रखें।`;
      or = `ଆଗରେ ଗାଁ ଅଛି। ${a.z.adv} ରୁ କମ୍ ଗତିରେ ଚଲାନ୍ତୁ।`;
    } else {
      sign = P.veh.heavy ? 40 : "⤓";
      const km = Math.max(1, Math.round(a.d.km));
      en = `Steep ghat descent for ${km} kilometres. Use low gear. Do not ride the brakes.`;
      hi = `आगे ${km} किलोमीटर लंबी ढलान। निचले गियर में चलें, लगातार ब्रेक न दबाएँ।`;
      or = `ଆଗରେ ${km} କିଲୋମିଟର ଲମ୍ବା ଢାଲୁ ରାସ୍ତା। ଲୋ ଗିଅରରେ ଚଲାନ୍ତୁ।`;
    }
    setAlert({ en, hi, or, sign });
    log(`km ${fmtKm(sim.B.s)}: co-pilot says “${en}”`, "ai");
    speak(en, hi);
  }

  function setAlert(a) {
    const box = $("alert");
    if (!a) { box.className = "alert idle"; $("alertSign").textContent = "–"; $("alertEn").textContent = "Press Start to drive the corridor"; $("alertHi").textContent = "आगे मोड़ है? AageMod पहले बताएगा।"; $("alertOr").textContent = "ଆଗରେ ମୋଡ଼? AageMod ଆଗରୁ କହିବ।"; return; }
    box.className = "alert"; $("alertSign").textContent = a.sign; $("alertEn").textContent = a.en; $("alertHi").textContent = a.hi; $("alertOr").textContent = a.or;
    sim.lastAlert = performance.now();
  }

  function speak(en, hi) {
    const mode = $("voice").value;
    if (mode === "off" || !("speechSynthesis" in window)) return;
    const synth = window.speechSynthesis; synth.cancel();
    const voices = synth.getVoices();
    const vHi = voices.find((v) => /^hi/i.test(v.lang));
    const vEn = voices.find((v) => /en[-_]IN/i.test(v.lang)) || voices.find((v) => /^en/i.test(v.lang));
    if (mode === "hi" && vHi) { const u = new SpeechSynthesisUtterance(hi); u.voice = vHi; u.lang = vHi.lang; u.rate = 1.05; synth.speak(u); }
    const u2 = new SpeechSynthesisUtterance(en); if (vEn) { u2.voice = vEn; u2.lang = vEn.lang; } u2.rate = 1.05; synth.speak(u2);
  }

  function log(html, cls) { const d = el("div", cls, html); $("log").prepend(d); }

  function hud() {
    const A = sim.A, B = sim.B;
    $("spdA").textContent = Math.round(A.v); $("spdB").textContent = Math.round(B.v);
    $("subA").textContent = A.mode === "react" ? "Curve appears! Reacting…" : A.mode === "brake" ? "Braking hard" : A.mode === "hold" ? "In the bend" : "Holding free speed";
    const target = Math.round(at(P.prof, B.s) * 3.6);
    $("subB").textContent = B.v > target + 1 ? `Easing down to ${target}` : `Advised ${target} km/h`;
    $("scoreA").textContent = sim.overA; $("scoreB").textContent = sim.overB;
    $("kmNow").textContent = "km " + (B.s / 1000).toFixed(2);
    const nxt = P.curves.find((c) => c.s0 > B.s && c.safe < P.vdes - 10) ;
    const nv = P.villages.find((z) => z.s0 > B.s);
    let h = nxt, label = nxt ? `${nxt.dir} bend, safe ${nxt.safe} km/h` : "";
    if (nv && (!h || nv.s0 < h.s0)) { h = nv; label = "village, " + nv.adv + " km/h"; }
    if (h) { const dist = h.s0 - B.s; $("nextHaz").textContent = `Next: ${label} in ${dist > 1000 ? (dist / 1000).toFixed(1) + " km" : Math.round(dist) + " m"}`; $("prog").style.width = Math.max(0, Math.min(100, 100 - dist / 10)) + "%"; }
    else { $("nextHaz").textContent = "Next: clear road"; $("prog").style.width = "0%"; }
    if (sim.lastAlert && performance.now() - sim.lastAlert > 6000) { $("alert").className = "alert idle"; }
    sim.mA.setLatLng(latlngAt(A.s)); sim.mB.setLatLng(latlngAt(B.s));
    const now = performance.now();
    if (now - sim.camT > 400) { sim.camT = now; pilotMap.panTo(latlngAt(B.s), { animate: true, duration: .4 }); }
  }

  function finish() {
    pauseSim(); $("startBtn").textContent = "Drive again";
    const mA = sim.A.t2 / 60, mB = sim.B.t / 60;
    log(`<b>Trip over.</b> No warning: ${sim.overA} curves entered too fast. With AageMod: ${sim.overB}. Driving time ${mA.toFixed(1)} min vs ${mB.toFixed(1)} min: safety costs ${(mB - mA).toFixed(1)} extra minutes.`, sim.overA > sim.overB ? "ai" : "");
  }
})();
