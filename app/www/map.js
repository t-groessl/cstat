// Karte: MapLibre component of the Karte tab (inlined by app.py).
// Python -> map: "map-stations" (whole-day values per station), "map-hours" (24 values per station,
// category filter only), "map-stretches" (delay gained between neighbouring stations), "map-select"
// ({id} or {id: null}). Map -> Python: input map_station on click.
// Layers, colour, scope, density weight, hour slider and play run here only; new payloads never
// move the view. Controls carry data-map attributes and no ids, so Shiny does not bind them.
(function () {
  "use strict";
  const STYLE = "https://tiles.openfreemap.org/styles/positron";
  const BLANK = { version: 8, sources: {},
    layers: [{ id: "bg", type: "background", paint: { "background-color": "#eef0f2" } }] };
  const STYLE_TIMEOUT_MS = 10000;
  const PLAY_STEP_MS = 700;
  const MEASURE = {
    share: { word: "verspätet", fmt: (v) => pct(v), lab: (x) => pct0(x) },
    mean: { word: "im Mittel", fmt: (v) => mins(v), lab: (x) => de(x, x % 1 ? 1 : 0) + " min" },
    canc: { word: "ausgefallen", fmt: (v) => pct(v), lab: (x) => pct0(x) },
  };

  const de = (x, d = 1) => x.toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (x) => (x == null ? "–" : de(x * 100) + " %");
  const pct0 = (x) => de(x * 100, 0) + " %";
  const mins = (x) => (x == null ? "–" : de(x) + " min");

  const state = {
    cfg: null, map: null, styleLoaded: false, styleReady: false, fallback: false, glyphs: false,
    stations: null, hours: null, hourIdx: null, stretches: null,
    colorBy: "share", hour: null, scope: "major", dens: "traffic",
    showSt: true, showHeat: false, showStr: false, selected: null, timer: null,
  };
  window.__karte = state; // inspection from the browser console and the smoke test

  const q = (sel) => document.querySelector(sel);
  const ctl = (name) => q('[data-map="' + name + '"]');

  // ---------- features and expressions ----------
  function features() {
    const S = state.stations, H = state.hours, h = state.hour;
    const fc = { type: "FeatureCollection", features: [] };
    if (!S) return fc;
    for (let i = 0; i < S.id.length; i++) {
      let v, n, nd;
      if (h == null) {
        v = S[state.colorBy][i]; n = S.n[i]; nd = S.nd[i];
      } else {
        const j = state.hourIdx ? state.hourIdx.get(S.id[i]) : undefined;
        if (j === undefined) { v = null; n = 0; nd = 0; }
        else { v = H["h_" + state.colorBy][j][h]; n = H.h_n[j][h] * 24; nd = H.h_nd[j][h] * 24; }
      }
      fc.features.push({ type: "Feature", geometry: { type: "Point", coordinates: [S.lon[i], S.lat[i]] },
        properties: { sid: S.id[i], name: S.name[i], major: S.major[i] ? 1 : 0, n, nd, v: v == null ? -1 : v } });
    }
    return fc;
  }

  function stretchFeatures() {
    const T = state.stretches;
    const fc = { type: "FeatureCollection", features: [] };
    if (!T) return fc;
    for (let i = 0; i < T.n.length; i++) {
      fc.features.push({ type: "Feature", id: i, // index into state.stretches, for the tooltip
        geometry: { type: "LineString", coordinates: [[T.a_lon[i], T.a_lat[i]], [T.b_lon[i], T.b_lat[i]]] },
        properties: { n: T.n[i], gain: T.gain[i] } });
    }
    return fc;
  }

  // Station name by coordinates, for the stretch tooltip (both payloads round to 5 decimals). Rendered
  // features carry tile-rounded coordinates, so callers pass the payload's own values.
  function nameAt(lon, lat) {
    const S = state.stations;
    if (!S) return "?";
    if (!state.nameIdx || state.nameIdx.src !== S) {
      state.nameIdx = new Map(S.id.map((_, i) => [S.lon[i] + "," + S.lat[i], S.name[i]]));
      state.nameIdx.src = S;
    }
    return state.nameIdx.get(lon + "," + lat) || "?";
  }

  function colorExpr() {
    const e = ["interpolate", ["linear"], ["get", "v"]];
    state.cfg.stops[state.colorBy].forEach((x, k) => e.push(x, state.cfg.scale[k]));
    return ["case", ["<", ["get", "v"], 0], state.cfg.grey, e];
  }

  // Circle radius by zoom; `extra` widens it for the selection ring ("zoom" must stay top-level).
  const radius = (extra = 0) => ["interpolate", ["linear"], ["zoom"],
    5, ["+", extra, ["max", 1.6, ["*", 0.011, ["sqrt", ["get", "n"]]]]],
    9, ["+", extra, ["max", 3, ["*", 0.03, ["sqrt", ["get", "n"]]]]],
    13, ["+", extra, ["max", 6, ["*", 0.06, ["sqrt", ["get", "n"]]]]]];

  function heatWeight() {
    // sqrt of all stops ("Verkehr") or of delayed stops ("Verspätungs-Hotspots"). Divisors checked on the
    // real bundle (2026-11-28): /300 saturated the whole west; 500 ~ 1200 * sqrt(typical share delayed 0.17).
    return state.dens === "traffic" ? ["/", ["sqrt", ["get", "n"]], 1200] : ["/", ["sqrt", ["get", "nd"]], 500];
  }

  function gainColor() {
    const e = ["interpolate", ["linear"], ["get", "gain"]];
    state.cfg.gain_stops.forEach((x, k) => e.push(x, state.cfg.gain_scale[k]));
    return e;
  }

  function scopeFilter() {
    const all = state.scope === "all" || (state.map && state.map.getZoom() >= 8);
    return all ? null : ["==", ["get", "major"], 1];
  }

  // ---------- layers ----------
  function restyleBase(map) {
    for (const l of map.getStyle().layers) {
      if (l.type === "symbol" && l.layout && l.layout["text-field"]) {
        map.setLayoutProperty(l.id, "text-field", ["coalesce", ["get", "name:de"], ["get", "name"]]);
      }
      if (l.id.startsWith("railway")) {
        map.setLayerZoomRange(l.id, 7, 24);
        if (l.type === "line" && !l.id.includes("dashline")) {
          map.setPaintProperty(l.id, "line-color", "#6a737e");
          map.setPaintProperty(l.id, "line-width", ["interpolate", ["linear"], ["zoom"], 7, 0.6, 10, 1.4, 14, 3]);
        }
      }
    }
  }

  function addLayers() {
    const map = state.map;
    state.glyphs = !!map.getStyle().glyphs;
    if (!state.fallback) restyleBase(map);
    map.addSource("str", { type: "geojson", data: stretchFeatures() });
    map.addLayer({ id: "str", type: "line", source: "str",
      layout: { "line-cap": "round", "line-sort-key": ["get", "n"], visibility: state.showStr ? "visible" : "none" },
      paint: { "line-color": gainColor(),
        "line-width": ["interpolate", ["linear"], ["zoom"],
          5, ["max", 0.6, ["*", 0.006, ["sqrt", ["get", "n"]]]],
          10, ["max", 1.5, ["*", 0.03, ["sqrt", ["get", "n"]]]]],
        // Fades from zoom 9 on, so the base map's tracks show through when zoomed in.
        "line-opacity": ["interpolate", ["linear"], ["zoom"], 9, 0.95, 12, 0.35] } });
    map.addSource("st", { type: "geojson", data: features() });
    map.addLayer({ id: "heat", type: "heatmap", source: "st", layout: { visibility: state.showHeat ? "visible" : "none" },
      paint: { "heatmap-weight": heatWeight(),
        "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 5, 14, 10, 40], "heatmap-opacity": 0.7,
        "heatmap-color": ["interpolate", ["linear"], ["heatmap-density"],
          0, "rgba(43,92,138,0)", 0.3, "rgba(43,92,138,0.35)", 0.7, "rgba(43,92,138,0.7)", 1, "#16324f"] } });
    map.addLayer({ id: "st", type: "circle", source: "st", filter: scopeFilter(),
      layout: { "circle-sort-key": ["get", "n"], visibility: state.showSt ? "visible" : "none" },
      paint: { "circle-color": colorExpr(), "circle-radius": radius(),
        "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.8 } });
    map.addLayer({ id: "st-sel", type: "circle", source: "st", filter: selFilter(),
      layout: { visibility: state.showSt ? "visible" : "none" },
      paint: { "circle-color": "rgba(0,0,0,0)", "circle-radius": radius(2),
        "circle-stroke-color": "#1d2733", "circle-stroke-width": 2.5 } });
    if (state.glyphs) {
      // The fallback style has no glyphs, so labels exist only on the real base map.
      const text = { "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": 11.5,
        "text-offset": [0, 1.1], "text-anchor": "top", "symbol-sort-key": ["-", 0, ["get", "n"]],
        visibility: state.showSt ? "visible" : "none" };
      const paint = { "text-color": "#4d5866", "text-halo-color": "#ffffff", "text-halo-width": 1.4 };
      map.addLayer({ id: "st-lab", type: "symbol", source: "st", minzoom: 6.3,
        filter: ["==", ["get", "major"], 1], layout: text, paint });
      map.addLayer({ id: "st-lab-all", type: "symbol", source: "st", minzoom: 10,
        filter: ["==", ["get", "major"], 0], layout: text, paint });
    }
  }

  const selFilter = () => ["==", ["get", "sid"], state.selected == null ? "" : state.selected];
  const STATION_LAYERS = ["st", "st-sel", "st-lab", "st-lab-all"];
  const vis = (id, on) => state.map.getLayer(id) && state.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");

  function redraw() {
    legend();
    if (!state.styleReady) return;
    const map = state.map;
    map.getSource("st").setData(features());
    map.setPaintProperty("st", "circle-color", colorExpr());
    map.setPaintProperty("heat", "heatmap-weight", heatWeight());
    markHourBar();
  }

  // ---------- panels ----------
  function legend() {
    if (!state.cfg) return;
    const m = MEASURE[state.colorBy], stops = state.cfg.stops[state.colorBy];
    ctl("ramp").style.background = "linear-gradient(90deg," + state.cfg.scale.join(",") + ")";
    ctl("ramp-lab").innerHTML = [stops[0], stops[2], stops[4]]
      .map((x, k) => "<span>" + m.lab(x) + (k === 2 ? "+" : "") + "</span>").join("");
    const all = ctl("scope").querySelector('button[data-v="all"]');
    if (all && state.stations) all.textContent = "Alle " + state.stations.id.length.toLocaleString("de-DE");
  }

  function hourNote() {
    const on = state.hour != null && state.stations && state.stations.months_filtered;
    ctl("hour-note").hidden = !on;
  }

  function markHourBar() {
    document.querySelectorAll("#station-card .bars i").forEach((el) =>
      el.classList.toggle("now", state.hour != null && +el.dataset.h === state.hour));
  }

  function setHour(h) {
    state.hour = h;
    const range = ctl("hour");
    range.disabled = h == null;
    if (h != null) range.value = h;
    ctl("clock").textContent = h == null ? "Ganzer Tag" : String(h).padStart(2, "0") + ":00";
    const btn = ctl("allday");
    btn.textContent = h == null ? "Nach Stunde" : "Ganzer Tag";
    btn.classList.toggle("on", h != null);
    hourNote();
    redraw();
  }

  function stopPlay() {
    if (state.timer) clearInterval(state.timer);
    state.timer = null;
    ctl("play").textContent = "▶";
    ctl("play").title = "Tag abspielen";
  }

  function wirePanels() {
    ctl("lyr-st").addEventListener("change", (e) => {
      state.showSt = e.target.checked;
      if (state.styleReady) STATION_LAYERS.forEach((id) => vis(id, state.showSt));
    });
    ctl("lyr-str").addEventListener("change", (e) => {
      state.showStr = e.target.checked;
      ctl("str-legend").hidden = !state.showStr;
      if (state.styleReady) vis("str", state.showStr);
    });
    ctl("lyr-heat").addEventListener("change", (e) => {
      state.showHeat = e.target.checked;
      ctl("dens").hidden = !state.showHeat;
      if (state.styleReady) vis("heat", state.showHeat);
    });
    segmented("scope", (v) => { state.scope = v; if (state.styleReady) state.map.setFilter("st", scopeFilter()); });
    segmented("dens", (v) => { state.dens = v; redraw(); });
    ctl("color").addEventListener("change", (e) => { state.colorBy = e.target.value; redraw(); });
    ctl("hour").addEventListener("input", (e) => { stopPlay(); setHour(+e.target.value); });
    ctl("allday").addEventListener("click", () => { stopPlay(); setHour(state.hour == null ? +ctl("hour").value : null); });
    ctl("play").addEventListener("click", () => {
      if (state.timer) return stopPlay();
      ctl("play").textContent = "❚❚";
      ctl("play").title = "Anhalten";
      setHour(state.hour == null ? 4 : state.hour);
      state.timer = setInterval(() => setHour((state.hour + 1) % 24), PLAY_STEP_MS);
    });
    legend();
  }

  function segmented(name, onPick) {
    const box = ctl(name);
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      onPick(b.dataset.v);
    });
  }

  // ---------- map ----------
  function notice(text) {
    const el = document.createElement("div");
    el.className = "map-notice";
    el.textContent = text;
    q("#map-stage").appendChild(el);
  }

  function useFallback() {
    // Only when the base style itself never arrived; errors after that (a tile, a layer) are not an outage.
    if (state.styleLoaded || state.fallback) return;
    state.fallback = true;
    notice("Hintergrundkarte nicht erreichbar");
    state.map.setStyle(BLANK);
  }

  function initMap() {
    const el = document.getElementById("map");
    state.cfg = JSON.parse(el.dataset.config);
    wirePanels();
    if (!window.maplibregl) {
      el.classList.add("map-offline");
      el.textContent = "Karte nicht verfügbar (keine Internetverbindung)";
      return;
    }
    const map = new maplibregl.Map({ container: el, style: STYLE, center: [10.45, 51.2], zoom: 5.55,
      minZoom: 4.5, maxZoom: 16, attributionControl: { compact: true } });
    state.map = map;
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    const timeout = setTimeout(useFallback, STYLE_TIMEOUT_MS);
    map.on("error", (e) => {
      if (state.styleLoaded) console.warn("Karte:", e && e.error && e.error.message);
      else useFallback();
    });
    map.on("style.load", () => {
      clearTimeout(timeout);
      state.styleLoaded = true;
      addLayers();
      state.styleReady = true;
    });
    const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 });
    map.on("mousemove", "st", (e) => {
      map.getCanvas().style.cursor = "pointer";
      const p = e.features[0].properties, m = MEASURE[state.colorBy];
      const when = state.hour == null ? "" : String(state.hour).padStart(2, "0") + " Uhr: ";
      const div = document.createElement("div");
      const b = document.createElement("b");
      b.textContent = p.name;
      div.append(b, document.createElement("br"),
        when + (p.v < 0 ? "zu wenige Daten" : m.fmt(p.v) + " " + m.word));
      pop.setLngLat(e.lngLat).setDOMContent(div).addTo(map);
    });
    map.on("mouseleave", "st", () => { map.getCanvas().style.cursor = ""; pop.remove(); });
    const strPop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 6 });
    map.on("mousemove", "str", (e) => {
      if (map.queryRenderedFeatures(e.point, { layers: ["st"] }).length) return strPop.remove(); // station wins
      const f = e.features[0], p = f.properties, T = state.stretches, i = f.id;
      const div = document.createElement("div");
      const b = document.createElement("b");
      b.textContent = nameAt(T.a_lon[i], T.a_lat[i]) + " – " + nameAt(T.b_lon[i], T.b_lat[i]);
      const g = p.gain >= 0 ? "+" + de(p.gain) + " min Verspätung je Fahrt" : "holt " + de(-p.gain) + " min auf je Fahrt";
      div.append(b, document.createElement("br"), g, document.createElement("br"),
        p.n.toLocaleString("de-DE") + " Fahrten");
      strPop.setLngLat(e.lngLat).setDOMContent(div).addTo(map);
    });
    map.on("mouseleave", "str", () => strPop.remove());
    map.on("click", "st", (e) => {
      if (window.Shiny && Shiny.setInputValue) {
        Shiny.setInputValue("map_station", e.features[0].properties.sid, { priority: "event" });
      }
    });
    map.on("zoomend", () => { if (state.styleReady) map.setFilter("st", scopeFilter()); });
    // The panel is hidden while another tab is open; keep the canvas in step with the stage.
    new ResizeObserver(() => map.resize()).observe(q("#map-stage"));
  }

  function registerHandlers() {
    if (!window.Shiny || !Shiny.addCustomMessageHandler) return setTimeout(registerHandlers, 50);
    Shiny.addCustomMessageHandler("map-stations", (p) => { state.stations = p; hourNote(); redraw(); });
    Shiny.addCustomMessageHandler("map-stretches", (p) => {
      state.stretches = p;
      if (state.styleReady) state.map.getSource("str").setData(stretchFeatures());
    });
    Shiny.addCustomMessageHandler("map-hours", (p) => {
      state.hours = p;
      state.hourIdx = new Map(p.id.map((id, j) => [id, j]));
      if (state.hour != null) redraw();
    });
    Shiny.addCustomMessageHandler("map-select", (p) => {
      state.selected = p.id;
      if (state.styleReady) state.map.setFilter("st-sel", selFilter());
    });
  }

  function start() {
    const el = document.getElementById("map");
    if (!el) return setTimeout(start, 100);
    initMap();
    // The card is re-rendered by Shiny; outline the current hour's bar again each time.
    new MutationObserver(markHourBar).observe(q("#station-card"), { childList: true, subtree: true });
  }

  // Data that arrives before the style is ready is kept in state and drawn by addLayers().
  registerHandlers();
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
