# Map-first start page – Design (amendment to v1.0)

Date: 2026-11-26 · Author: Claude (with Tobias) · Status: **approved by Tobias on 2026-11-26**

Amends `2026-11-04-zugverspaetung-eda-app-design.md`. Where the two disagree, this document wins. Mockup with real data (throwaway, not in the repo): `.superpowers/brainstorm/14537-1795678735/content/map-layout.html`, layout A.

## 1. Intent

Tobias wants the app to open on a zoomable map of the German rail network instead of a page of KPIs. The map is a component of its own, not a chart: stations, the stretches between them, traffic density and delay hotspots are layers, and controls decide what is drawn. It is the entry point for the pitch (whole country, zoom into a region, click a station) and for a traveller (how bad is my station, at which hour), and it leads into the analysis tabs, which stay as they are because they carry the graded course content.

The map answers two questions:

1. **Where is it bad?** Stations coloured by share delayed, mean delay or share cancelled.
2. **Where does delay build up?** Stretches between neighbouring stations coloured by the delay a train gains or makes up while running between them. A big station often looks bad only because it inherits delay from upstream; this layer shows where the delay arises.

## 2. Goals, non-goals, anti-goals

**Goals**
- The Karte tab is the first tab and the start page, full-bleed map with floating panels (layout A in the mockup).
- Smooth zoom and pan over all ~5,400 stations and ~8,000 stretches; the view stays where it is when filters change.
- Hour slider with play button: the map shows one hour of the day, so the rush-hour pattern becomes visible.
- Click a station: a card with its figures and hourly profile; "Ganzes Profil öffnen" opens the Bahnhöfe & Linien tab with the station selected.
- Same look across the whole app (typeface, colours), so the map and the plotly tabs read as one product.

**Non-goals**
- Lines following real track geometry. Stretches are drawn as straight lines between stations; matching them to OpenStreetMap tracks is a project of its own.
- A switch between our model and DB's forecasts (dropped 2026-11-21: the data holds DB's earlier forecasts for only about half the stops, at lead times set by the collector's 6-hour rhythm). Possible extra for the optional forecast tab.
- Satellite imagery (Google tiles are not allowed in other map libraries; free imagery makes the data colours hard to read).
- Month-resolved hour slider (decided 2026-11-26: whole year only, see §5).
- A polished phone layout. The page must not break on a phone; how panels collapse is left to the builder.

**Anti-goals**
- A map that looks impressive but misleads: hourly or station values from a handful of stops coloured like solid results, or the slider silently ignoring the month filter.
- Anything that looks like an official DB product (no DB red, no DB typeface or logo).
- A map that blocks the course tabs: the stretch layer must not delay the Zeitmuster/Zusammenhänge/Cluster work.

## 3. Constraints

- Everything from the v1.0 spec and the plan's Global Constraints still holds, except the points in §8.
- Shinylive on GitHub Pages remains the host; the app must work there and in a local `shiny run`.
- Runtime Python dependencies stay the seven pins. The map adds no Python package; it adds one JavaScript library (MapLibre GL JS) and a free tile service.
- Bundle limits unchanged: every file < 25 MiB, total < 50 MB. Expected total after this change: about 22 MB (§5).
- Budget: Tobias decided on 2026-11-21 that the map work does not take hours from other features; the 60 h figure is an estimate.

## 4. Approaches (decided 2026-11-21)

| Approach | Trade-off | Decision |
|---|---|---|
| Plotly `scatter_mapbox` (the v1.0 plan) | no new dependency; but it stays a chart, resets its view on re-render unless updated in place, one colour per line trace (stretches binned into ~5 colours), limited styling | rejected: Tobias asked for a map that is its own component |
| ipyleaflet through shinywidgets | real map widget, layer control, Python click handlers; new Python dependency not in the Pyodide distribution (installed from PyPI at load), untested in Shinylive, Leaflet struggles with ~8,000 styled lines | rejected |
| **Own MapLibre GL JS component** | WebGL, fast with thousands of features, layer switches and slider run in the browser without a Python round trip, view persists, full control of the look; costs ~200–300 lines of JavaScript that pytest cannot cover, and reverses the v1.0 call "no custom JS" | **chosen** |

Background map (decided 2026-11-21): **light vector map with the real tracks**, OpenFreeMap's `positron` style (free, no key, attribution "OpenFreeMap © OpenMapTiles Data from OpenStreetMap"), restyled so railway lines appear from zoom 7 and darker than the default. Checked in the mockup: tracks show at zoom ~9 as grey dashed lines. Place names switched to German (`name:de`).

## 5. Data (changes to the bundle)

Measured on 2026-11-26 against the committed bundle and the interim files.

**Physical stations.** db-stations ids group EVA numbers: 5,447 EVAs → 5,415 matched → 5,368 physical stations (43 of them carry several EVAs, e.g. Hamburg Hbf and its S-Bahn EVA); 32 EVAs stay unmatched. No station name maps to two different db-stations ids, but names are still never keys. Change: `stations` gets a column `station_id` (the db-stations id as a string; for unmatched EVAs the EVA itself). The app aggregates by `station_id` for the map (measures are additive); all tables stay keyed by `eva`.

**Large stations.** "Top 100 by stops" picks mostly S-Bahn stops (43 of them in Berlin). New definition used everywhere: `is_major` = db-stations `category` 1 or 2 → **107 physical stations** (23 + 84) spread over the country. This replaces `n_major` in `build_stations` and changes `agg_major_hour_weekday_type` and `stops_sample.is_major` accordingly.

**`agg_station_hour_type`** (replaces `agg_station_hour`): eva, hour, train_category + the standard measures (`n_stops`, `n_valid`, `sum_delay`, `n_delayed`, `n_canceled`), over the whole window. 220,821 rows, ~2 MB. Feeds the hour slider and the station card. All three colourings (share delayed, mean delay, share cancelled) work per hour.

**`agg_stretch`** (new): one row per undirected pair of neighbouring stations × train_category × month.
- Pairs come from consecutive stops of the same ride: same `ride_key`, `route_pos` < 100 on both, positions exactly `p − 1` and `p` (gaps break the pair, additional stops never take part), different EVAs.
- Columns: `eva_a`, `eva_b` (`eva_a < eva_b` as strings), train_category, month, `n_runs` (stretch traversals), `n_gain` (traversals where both delays below exist), `sum_gain`.
- **Gain** of one traversal = `arr_delay` at the later stop − `dep_delay` at the earlier stop (the interim column `prev_dep_delay`). So it measures time lost or made up *while running*, not while standing at a station. NULL if either side is NULL (label rules from the plan apply unchanged: plan copies, stale forecasts, cancellations, Bus/SEV carry no delay).
- Both directions are pooled; the map draws one line per pair.
- Measured on 2026-03: 11,892 rows, 8,272 distinct pairs, 13.8 M traversals, 94.5 % with a gain value, 2.6 s. Expected for 12 months: ~145 k rows, ~1.5–2 MB, well under a minute. Built from the interim files with a window over `ride_key`; no rerun of the per-month transform.
- Nonstop long-distance stretches (e.g. ICE Hamburg–Berlin) become long straight lines. Intended: they are real stretches; the line style makes the straight-line nature obvious (thin, semi-transparent at high zoom).
- The app pools by `station_id` pair and drops pairs inside one physical station.

**Size after the change:** ~19 MB − 1 MB (`agg_station_hour`) + 2 MB + 2 MB ≈ 22 MB.

## 6. The map page (layout A)

```
┌ Zugverspätungen  [Karte] Zeitmuster Bahnhöfe&Linien … Über   [Filter ▾] ┐
│ ┌Ebenen──────────┐                                    ┌Köln Hbf──────┐ │
│ │☑ Bahnhöfe      │                                    │33,2 % 7,3 min│ │
│ │  (Große | Alle)│          full-bleed map            │▁▃▅▇ per hour │ │
│ │☐ Strecken      │                                    │[Ganzes Profil│ │
│ │☐ Dichte (▾)    │                                    │  öffnen]     │ │
│ │Farbe ▾ + Legende│                                   └──────────────┘ │
│ └────────────────┘                                                     │
│ ┌KPIs───────────┐  ┌ ▶ ─────●───── 17:00 [Ganzer Tag] ┐                │
└────────────────────────────────────────────────────────────────────────┘
```

- **Layer panel (top left):** Bahnhöfe on (default: large stations; switch to all), Strecken off, Dichte off; colour selector (Anteil verspätet ab 6 min / Durchschnittliche Verspätung / Anteil ausgefallen) with its legend; stretch legend appears when the layer is on.
- **Dichte:** a heat surface instead of dots, darker where more stops are. A small selector weights it by all stops ("Verkehr") or by delayed stops ("Verspätungs-Hotspots").
- **Stations:** circle area ∝ stops, colour by the chosen measure on a fixed scale per measure (fixed so slider frames are comparable). Stations with too few valid stops for the shown value are grey ("zu wenige Daten"); threshold n_valid ≥ 20 per value (my call). Labels for large stations from zoom ~6.3. At zoom ≥ 8 all stations show even in "Große" mode (mockup behaviour).
- **Stretches:** width ∝ √traversals, diverging colour: blue = time made up, grey ≈ 0, orange→dark red = time lost; pairs with `n_gain` < 30 not drawn (my call). Opacity drops from zoom ~10 so the real tracks take over.
- **Hour slider (bottom):** "Ganzer Tag" by default; ▶ plays 0–23 h in ~0.7 s steps. The slider respects the train-type filter but not the month filter; when months are filtered and the slider is on an hour, a short note under the slider says "Stundenwerte: ganzes Jahr" (anti-goal: no silent mismatch).
- **KPIs (bottom left):** Pünktlichkeit, Verspätung im Mittel, Ausfallquote for the current filter, with the period line.
- **Station card (right):** name, stops per year, the three figures, 24 hour bars (current hour outlined), "Ganzes Profil öffnen" → switches to Bahnhöfe & Linien with the station selected. Closable; empty state "Klicke auf einen Bahnhof, um sein Profil zu sehen."
- **Global filters (months, train category):** in a "Filter" control in the top bar that applies to every tab (my call; the mockup had them in the layer panel, which would not serve the other tabs). Bus/SEV off by default as before.
- Hover tooltip: station name and the shown value.
- **Data sources per element:** whole-day station values and KPIs from `agg_station_month_type` (respect months and categories); hourly values and the card's bars from `agg_station_hour_type` (categories only); stretches from `agg_stretch` (months and categories), colour = `sum_gain / n_gain`. Stations without coordinates (the 32 unmatched EVAs) are not drawn; their count is reported in the Datenqualität tab as before.

## 7. How it gets built

- **Component:** `app/www/map.js` (plus CSS) with MapLibre GL JS **4.7.1**. Python → map: `session.send_custom_message` with compact payloads (stations per `station_id`: coords, n_stops, per-measure values for the whole day and per hour; stretches: coords, traversals, gain). Map → Python: `Shiny.setInputValue("map_station", station_id, {priority: "event"})`. Layer toggles, colour choice, slider and play run in JavaScript; Python only recomputes payloads when months or categories change.
- **Library delivery:** MapLibre is loaded from a pinned CDN URL in the browser build. For the local run, the builder decides during the spike whether to vendor the ~800 KB library into `app/www/` (works offline; it then also lands in `app.json`) or load it from the CDN.
- **Offline behaviour:** the background map needs internet. Without it, the page must still show stations and stretches on a plain background with a one-line notice ("Hintergrundkarte nicht erreichbar"), not a blank area or an error. The rest of the app works offline as before.
- **Python side:** payload builders in a module (e.g. `app/mapdata.py`) as pure functions over the bundle tables, tested with pytest on the fixture bundle. The JavaScript is checked with a scripted headless-browser smoke test (Playwright with software WebGL worked on 2026-11-26), not in pytest.
- **Look (whole app):** one typeface, Archivo (Google Fonts, variable width; narrow cut with tabular figures for numbers), system font fallback. Quiet neutral UI, colour reserved for data: delay scale yellow → dark red, gain scale blue ↔ orange/red. Final values are validated with the `dataviz` skill before `app/charts.py` and the map use them; plotly tabs use the same palette and font through `base_layout`.
- **Spike first (throwaway, 1–2 h, not committed):** a minimal Shiny Express app with the MapLibre component, run (1) locally with `shiny run` and (2) as a locally served Shinylive export. It checks: library and tiles load, custom messages both ways, a click reaching Python, payload size and redraw time with all stations and stretches. No push to GitHub needed (the Pages sub-path was verified on 2026-11-04).

**Order of work.** (1) spike; (2) data changes for stations, `is_major`, `agg_station_hour_type`; (3) map page with stations, slider, card, KPIs and global filters (replaces Task 7's Überblick); (4) GitHub Pages workflow (Task 8) as planned; (5) the course tabs as planned; (6) `agg_stretch` and the stretch + density layers as a later separate task, so the course tabs never wait on them. Hotspot weighting of Dichte comes with (3) since it only needs station data.

## 8. What this supersedes

In the v1.0 spec:
- §6 tab 1 "Überblick" → the Karte tab described here (KPIs move onto the map page).
- §7 "plotly `scatter_mapbox` … for maps" and "Bootstrap via Shiny's default theme; no custom JS" → MapLibre component and the look in §7 above. Plotly stays for all charts.
- §4 table list: `agg_station_hour` → `agg_station_hour_type`; new `agg_stretch`; `stations.station_id`.

In the plan (`2026-11-04-zugverspaetung-eda-app.md`):
- Global Constraints: chart/map bullet (maps no longer `px.scatter_mapbox`), the JS exception, `is_major` definition; Bundle schema rows for `stations`, `agg_station_hour*`, `agg_stretch`.
- Task 3 (`build_stations`: `station_id`, `is_major` by category, `n_major` removed), Task 4 (`agg_station_hour_type`, later `agg_stretch`), Task 5 (rebuild aggregates with `--skip-interim`, manifest), Task 6 (`TABLES` list in `app/loader.py`), Task 7 (rewritten as the map page), Task 10 (station profile accepts a preselected station), plus new tasks for the spike and the stretch layer.

Committed code that changes: `etl/stations.py`, `etl/aggregate.py`, `etl/build.py`, `app/loader.py`, `tests/conftest.py` (fixture bundle), `tests/test_stations.py`, `tests/test_aggregate.py`, and the committed `data/processed/` bundle.

## 9. Left to the builder

Exact colour values (after the `dataviz` check), slider speed, label zoom levels, tooltip wording, payload encoding, vendoring vs. CDN for MapLibre (decided in the spike), panel behaviour on narrow screens, how the "Filter" control looks in the top bar, and the threshold values marked "my call" above if the data suggests better ones.
