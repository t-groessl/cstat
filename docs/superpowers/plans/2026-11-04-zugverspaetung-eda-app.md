# Zugverspätungen explorieren – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Shiny-for-Python app (German UI) that explores one year of Deutsche Bahn stop-level delay data with the DSKIM1010 toolkit (distributions, Cramér's V, η², IV/WoE, mosaic plots, parallel coordinates, k-means/PCA), runs locally from a small committed data bundle and as a Shinylive export on GitHub Pages.

**Architecture:** Stage A (`etl/`) turns 12 raw monthly parquet files plus their 12 change files (window 2025-11-03 to 2026-10-31, 178.4 M stops) into per-month interim files with a label class per stop and then into a bundle of additive aggregate tables plus a 600 k-row stop sample in `data/processed/` (< 50 MB, committed). Stage B (`app/`) is one Shiny Express code base: `loader.py` reads the bundle from disk locally or via `pyfetch` in the browser; `stats.py`, `charts.py`, `cluster.py` hold the analysis and plotting; `app.py` holds only UI and render functions. Ratios are never stored, only counts and sums, so every tab can re-aggregate under the global month/category filters.

**Tech Stack:** Python 3.12 (floor 3.11), uv, Shiny for Python 1.9 (Express), shinywidgets 0.8, plotly 5.23, pandas 2.2.3, DuckDB 1.1.2, pyarrow 18.1.0, scikit-learn 1.6.1 (scipy via sklearn); dev only: huggingface-hub, holidays, shinylive 0.8.13, pytest, httpx. GitHub Actions + GitHub Pages for the hosted build.

**Spec:** `docs/superpowers/specs/2026-11-04-zugverspaetung-eda-app-design.md` (v1.0, approved 2026-11-04), amended by `docs/superpowers/specs/2026-11-26-map-first-design.md` (approved 2026-11-26; wins where they differ). Facts verified on the real October 2026 file on 2026-11-04 are recorded in "Data facts" below; where they refine the spec, this plan wins.

**Revision 2 (2026-11-19).** Updated after notebooks 02 (full coverage) and 03 (label quality), which came after the first version:
1. The window starts on 2025-11-03, and every row is taken only from the file of its planned month.
2. Every stop gets a label class from notebook 03. This needs the monthly *change* files as a second ETL input. Plan copies, stale DB forecasts and Bus/SEV no longer count as delay measurements; rows without a train type leave the data.
3. Rides are keyed per day (`ride_key`). The previous-stop delay needs a position step of exactly 1 and a reported departure. Additional stops (position ≥ 100) stay out of route profiles.
4. Two new bundle tables (`dq_daily`, `collector_runs`) and new `data_quality` columns feed a richer Datenqualität tab.
5. The test fixture moved to January 2026 and covers every label class.
6. Commands are for Linux; the project lives at `/media/win/Projects/CSTAT`.

**Revision 3 (2026-11-26).** Map-first start page (amendment spec). Tasks 1–6 are done and unchanged. Task 7 is now a throwaway MapLibre spike; Task 8 adds physical station ids, redefines large stations as DB category 1–2 and replaces `agg_station_hour` with `agg_station_hour_type`; Tasks 9–10 build the app shell and the MapLibre Karte tab (replacing the Überblick tab and the plotly map); the old Tasks 8–16 become Tasks 11–16 and 18–20; Task 17 adds the stretch table and map layer after the course tabs.

Already done before Task 1: raw and change files for 2025-11..2026-10 and `db-stations-full.ndjson` are in `data/raw/`; the branch is `main`. Precondition: a baseline commit holding spec, plan and notebooks 01–03 (staged on 2026-11-19, waiting for 1Password signing). If `git log` is empty, stop and ask Tobias. Where the 2026-11-04 "Data facts" block disagrees with "Data facts (2026-11-05/06)", the newer block wins.

## Global Constraints

- Runtime dependencies of the app are exactly: shiny>=1.9,<2, shinywidgets>=0.8,<0.9, plotly==5.23.0, pandas==2.2.3, duckdb==1.1.2, pyarrow==18.1.0, scikit-learn==1.6.1 (pinned to Shinylive 0.10.16 / Pyodide 0.27.7). Nothing else is imported under `app/`. **No polars anywhere.**
- `requires-python = ">=3.11"`, `.python-version` = 3.12. After any dependency change: `uv lock && uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt`.
- Every file in `data/processed/` < 25 MiB, bundle total < 50 MB, plain git files (no LFS). `data/raw/` and `data/interim/` are gitignored.
- Window and deduplication: with `plan_ts = coalesce(arrival_planned_time, departure_planned_time, time)`, a row belongs to month `m` only if it comes from `data-m.parquet` **and** `strftime(plan_ts, '%Y-%m') = m` (boundary days appear in two files). Rows with `plan_ts < 2025-11-03` are dropped (1–2 November still belong to the 100-station regime). Window: 2025-11-03 to 2026-10-31, 178,426,050 rows.
- Ride key: `ride_key = train_line_ride_id || '-' || split_part(id, '-', -2)` (id = `<ride_id>-<YYMMDDHHMM start>-<pos>`). `train_line_ride_id` alone repeats every day. Every per-ride operation (lag, ride-level cancellation, route profile) partitions by `ride_key`.
- Label class, a port of notebook 03 §3 (cells 9 and 10), first match wins: `R1` no train type · `T1` Bus/SEV · `T2` cancelled, whole ride · `T3` cancelled, part of ride · `T4` first stop (no `arrival_planned_time`) · `R2` plan copy (arrival label source C: the stop never appears in a change snapshot with change information, or the newest such snapshot has no arrival time) · `T5` stale DB forecast (newest snapshot taken before the arrival time it reports) · `R3` more than 60 min early · `T6` 11–60 min early · `T7` over 180 min late · `K` reported. Stored as the short code. `snapshot_timestamp` is UTC: convert with `timezone('Europe/Berlin', timezone('UTC', snapshot_timestamp))` before comparing it with the naive Berlin-local plan and change times.
- Delay definitions: `arr_delay` = minutes from `arrival_planned_time` to `arrival_change_time`, set **only** for classes `K`, `T6`, `T7` and NULL for every other class (plan copy, stale forecast, more than 60 min early, Bus/SEV, cancelled, first stop). `dep_delay` = the same for departures, set only when the departure label source is "reported" and the stop is neither cancelled nor Bus/SEV. `delayed = arr_delay >= 6` (NULL when `arr_delay` is NULL); `canceled = arrival_is_canceled OR departure_is_canceled`. `prev_dep_delay` = `dep_delay` of the stop at `route_pos − 1` in the same `ride_key`, NULL when that stop is missing (position gap) or its `dep_delay` is NULL; additional stops (`route_pos >= 100`) neither get nor give a previous delay. The raw `delay_in_min` is the **departure** delay and is not used as the delay metric.
- Which rows count: interim files keep every window row, but the `stops` view used by all aggregates drops `R1` (no train type, no planned time), which is only counted in `data_quality.n_untyped`. All other rows count in `n_stops`; only rows with `arr_delay` count in `n_valid`. So Bus/SEV stays a selectable category for stop and cancellation counts, with `n_valid = 0`, and its delay views show the placeholder. The sidebar's default category selection is the three rail categories.
- Additional stops (`is_additional_stop`, numbered from 100) count as stops but never enter `agg_line_route`, `delay_gain` or any position-gap logic.
- Keys: `eva` stays the raw 8-character string with leading zero (e.g. `08011160`) in every table; station names are labels, never keys. Train categories are exactly `Fernverkehr`, `Regionalverkehr`, `S-Bahn`, `Bus/SEV`; weekdays are ISO 1 (Mo) to 7 (So); months are strings `YYYY-MM`.
- Charts: plotly figures returned by functions in `app/charts.py`, rendered with `shinywidgets.render_widget`. One palette (`CATEGORY_COLORS`, `DELAY_SCALE`, `GAIN_SCALE`) and one font (`FONT_FAMILY`, Archivo) for the whole app. Load the `dataviz` skill before writing `app/charts.py`.
- The Karte tab's map is the app's own component: `app/www/map.js` on MapLibre GL JS **4.7.1** (CDN or vendored per the Task 7 ruling), background `https://tiles.openfreemap.org/styles/positron` (no key; attribution shown by the map). Python talks to it only through `session.send_custom_message` (`map-stations`, `map-select`, `map-stretches`) and the input `map_station`. This is the only JavaScript in the app; the Cluster tab's small plotly map (`scatter_mapbox`, `scatter_map` does not exist in plotly 5.23) is the only other map.
- Stations: `station_id` (db-stations id, or the EVA when unmatched) groups the EVAs of one physical station; the map and station views aggregate by it, all bundle tables stay keyed by `eva`. Large station (`is_major`) = db-stations category 1 or 2 (107 physical stations).
- Data path rules for the two run modes: local = `Path(__file__).resolve().parent.parent / "data" / "processed"`; browser (`sys.platform == "emscripten"`) = `pyodide.http.pyfetch(base + "/data/<table>.parquet")` with `base = href.split("/shinylive/")[0]` from `js.location.href`. Nothing large may live inside `app/` (everything there is bundled into `app.json`).
- UI text German, code, comments, commit messages and docs English. Attribution in the Über tab and README: data "Deutsche Bahn" via piebro/deutsche-bahn-data (CC BY 4.0); station coordinates db-stations 5.0.2 (DB Station&Service data, CC BY 4.0).
- Branch `main` (the Pages workflow triggers on it). Commit after every task, no attribution lines in commit messages. Commits are SSH-signed through 1Password: if signing fails, stop and ask Tobias to unlock 1Password; never disable signing. Tobias creates the public GitHub repository himself (Claude cannot create public surfaces).
- Tests: pytest, synthetic fixtures only (no raw data in tests); `[tool.pytest.ini_options] pythonpath = [".", "app"]`.

## Data facts (verified 2026-11-04 on `data-2026-10.parquet`)

- 23 columns, types: VARCHAR for station_name, xml_station_name, eva, train_number, line_number, final_destination_station, train_type, replaced_train_type, replaced_train_number, train_line_ride_id, id; INTEGER for delay_in_min, train_line_station_num; TIMESTAMP_NS for time, arrival_planned_time, arrival_change_time, departure_planned_time, departure_change_time; BOOLEAN for arrival_is_canceled, departure_is_canceled, is_additional_stop, is_replacement_train, has_plan_record.
- October 2026: 15,211,477 rows, 5,295 EVAs, 102,203 rides, 744 of 744 hours present; `time` is never NULL and equals `coalesce(departure_change_time, departure_planned_time, arrival_change_time, arrival_planned_time)` in 100 % of rows.
- `delay_in_min = coalesce(departure diff, arrival diff)` in 99.95 % of rows, so it is the departure delay. Arrival delay (our metric) exists for 92.2 % of rows; origin stops (`train_line_station_num = 1`, 7.7 %) have no arrival. Arrival delay among non-cancelled stops: mean 3.15, median 1, p90 8, p99 32, range −131..1433 (fits int16); 16 % are ≥ 6 min.
- 3.5 % of stops are cancelled; 70 % of those carry `delay_in_min = 0`.
- 113 `train_type` values; regional traffic is mostly coded by operator (HLB, ARV, OE, BRB, NWB, ERB, NX, ag, …), so "everything else" must map to Regionalverkehr, not to a catch-all.
- 50 station names map to more than one EVA. EVA strings are 8 characters with a leading zero; db-stations ids are 7 digits without it. `full.ndjson` (7.5 MB, 5,388 records, all with location, `category` 1–7 and `federalState`) matches 5,224 EVAs by `id` and 44 more by `additionalIds` (Berlin Ostkreuz 08089028 → id 8011162); 27 EVAs with 0.4 % of stops stay unmatched. `data.ndjson` lacks `additionalIds` and is not used.
- A line key without direction mixes outbound and return runs (mode station per position only 31 %); with the destination appended it is 81 %. Line key: `train_type || ' ' || coalesce(line_number, train_number) || ' -> ' || coalesce(final_destination_station, '?')`.
- Nationwide German holidays in scope: 2025-12-25, 2025-12-26, 2026-01-01, 2026-04-03, 2026-04-06, 2026-05-01, 2026-05-14, 2026-05-25, 2026-10-03 (`holidays.country_holidays("DE", years=[2025, 2026])`, no subdivision). State holidays come from `subdiv=<code>` (codes BW, BY, BE, BB, HB, HH, HE, MV, NI, NW, RP, SL, SN, ST, SH, TH), e.g. Allerheiligen 2025-11-01 and Fronleichnam 2026-06-04 in Bayern. db-stations `federalState` values are exactly the 16 German state names (`Baden-Württemberg`, `Bayern`, …, `Thüringen`).

## Data facts (verified 2026-11-05/06 in notebooks 02 and 03; these win over the block above)

- Coverage: until 2025-11-02 only about 131 of the largest stations were collected; the first full all-station day is 2025-11-03 (5,297 stations). All 28 monthly files share the 23-column schema. A panel of 125 stations exists in all 28 months; it is a stretch goal for a two-winter comparison and not part of the bundle.
- Window 2025-11-03..2026-10-31 after deduplication: 178,426,050 rows. Label classes (notebook 03 §7): K 150,406,788 · R1 1,415,946 · R2 1,578,506 · R3 2,052 · T1 4,616,440 · T2 3,209,251 · T3 3,704,601 · T4 12,129,122 · T5 1,323,318 · T6 30,918 · T7 9,108. The ETL must reproduce these numbers exactly (Task 5 Step 6).
- How labels arise: per stop id the release keeps the newest change snapshot that carries change information. If that snapshot has no arrival time, the planned time is copied in and the delay reads 0. The collector runs about every 6 h on GitHub Actions, and DB's feed keeps a stop for about 6–7 h after its arrival, so a gap of more than 7 h between runs turns labels into stale forecasts or plan copies. Gaps over 7 h per month (notebook 03 cell 5): 1–3 until April 2026, then 10, 13, 36, 18, 36 and 52 from May to October. Reported share of rail arrival labels (cell 12): 99.07–99.56 % from November to June, 96.92–97.46 % from July to September, 91.87 % in October. 32 of 363 days have more than 5 % bad labels; the worst is 2026-08-28 with 33.9 %. Rebuilding the labels from the change files matches the release in 100 % of 156,987,287 arrival rows.
- Change files: `data/raw/monthly_processed_data_change/data-YYYY-MM.parquet`, 6.6 GB for the window, 41 columns including `id`, `snapshot_timestamp` (UTC), arrival and departure `change_time`, `cancellation_time`, `planned_status`, `change_status`, `train_label_type` and `replaced_train_*`. The "carries change information" predicate is `PASSES` in notebook 03 cell 9; port it verbatim, together with `arg_max_null` for the newest snapshot.
- Position gaps: with additional stops excluded, rides have gaps in about 0 % of Fernverkehr, 5 % of Regionalverkehr, 3 % of S-Bahn and 15–25 % of Bus/SEV rides, not linked to the outages. Rides with gaps are kept.
- Runtime: notebook 03 needs 30–250 s per month, about 35 min for 12 months, on 16 cores with `memory_limit = '20GB'` and a spill directory.

## Bundle schema (single source of truth; `data/processed/<name>.parquet`, zstd)

Measure columns, identical meaning everywhere: `n_stops` (all stops), `n_valid` (stops with `arr_delay` not NULL), `sum_delay` (sum of `arr_delay` over valid stops), `n_delayed` (`delayed` true), `n_canceled` (`canceled` true). Ratios (`mean_delay = sum_delay / n_valid`, `share_delayed = n_delayed / n_valid`, `share_canceled = n_canceled / n_stops`) are computed in the app.

| Table | Grain / columns | Rows (est.) |
|---|---|---|
| `stops_sample` | rows of the `stops` view (R1 excluded), 50,000 stops per month, deterministic (`order by hash(id)`): id, eva, station_name, train_type, train_category, line_key, route_pos, month, date, hour, weekday, is_holiday (state-level: holiday in the station's federal state, nationwide fallback for unmatched stations), arr_delay (Int16, nullable), dep_delay (Int16, nullable), delayed (bool, nullable), canceled, label_class (code), prev_dep_delay (Int16, nullable), is_major, station_category (Int8, nullable) | 600 k |
| `agg_station_month_type` | eva, month, train_category + measures | ~250 k |
| `agg_station_hour_type` | eva, hour, train_category + measures (all months); replaces `agg_station_hour` (Task 8) | 221 k |
| `agg_major_hour_weekday_type` | eva (is_major only), hour, weekday, train_category + measures | ~67 k |
| `agg_hour_weekday_type` | month, hour, weekday, train_category + measures | ~8 k |
| `agg_daily_type` | date, month, weekday, is_holiday_national, train_category + measures | ~1.5 k |
| `agg_line_route` | additional stops excluded; line_key, train_category, route_pos, station_name (mode), n_stops, n_valid, sum_delay, n_delayed, p50_delay, p90_delay; lines with ≥ 6,000 stops in the period | ~80 k |
| `agg_line_kpi` | line_key, train_category, n_stops, n_valid, n_stations, sum_delay, n_delayed, n_canceled, p50_delay, p90_delay, delay_gain (mean arr_delay at the last position below 100 minus at position 2) | ~3 k |
| `agg_station_kpi` | eva, name, is_major, category, n_stops, n_valid, sum_delay, n_delayed, n_canceled, p50_delay, p90_delay | ~5.3 k |
| `stations` | eva, station_id (db-stations id as string, EVA when unmatched), name, lat, lon, category (Int8), federal_state, n_stops, is_major (category 1–2), matched | ~5.4 k |
| `agg_stretch` | eva_a < eva_b (neighbouring stops of one `ride_key`, positions p−1 and p, both < 100), train_category, month, n_runs, n_gain, sum_gain (gain = `arr_delay` − `prev_dep_delay`); Task 17 | ~145 k |
| `data_quality` | month, n_stops, n_stations, hours_with_data, hours_expected (window days of the month × 24, so November has 28 days), n_canceled, n_replacement, n_additional, n_no_plan, n_no_arrival, n_duplicate_ids, n_planless_hours (planned hours, counted on the `interim` view, in which more than half of the rows have `has_plan_record` false; notebook 02 §4 — this is what the dataset README calls lost hours), n_untyped (R1, from the interim files), n_arr_labels (rail stops whose arrival label class is K, T5, T6, T7, R2 or R3), n_plan_copy (R2), n_stale (T5) | 12 |
| `dq_daily` | date, n_arr_labels, n_plan_copy, n_stale (rail categories only) | ~363 |
| `collector_runs` | run_start, run_end (Berlin local), n_requests, gap_h (hours to the next run start, NULL for the last); a run is a cluster of snapshot times with no pause over 30 min (notebook 03 §2) | ~1.5 k |
| `manifest.json` | built_at, months (list), rows_raw, tables {name: {rows, bytes}}, unmatched_stations {count, stops}, label_classes {code: rows} | – |

## Review Focus

1. Origin stops (no `arrival_planned_time`) must count in `n_stops` but never as delay 0 or as "pünktlich" → test in Task 2 (`test_origin_stop_has_null_delay`).
2. Cancelled stops carrying `delay_in_min = 0` must get `arr_delay` NULL, `delayed` NULL, `canceled` true → Task 2 (`test_canceled_stop_is_not_punctual`). The same holds for plan copies (R2) and stale forecasts (T5) → Task 2 (`test_label_classes_null_unreported_delays`).
3. An EVA with leading zero must join db-stations by 7-digit `id` and by `additionalIds`; unmatched EVAs stay in `stations` with `matched = false` and are counted in the Datenqualität tab → Task 3 (`test_eva_join_uses_id_and_additional_ids`).
4. An unknown or operator-coded `train_type` (e.g. `HLB`) must become `Regionalverkehr`, a NULL `train_type` must stay NULL (class R1, outside the `stops` view); the app's four categories must cover 100 % of the `stops` view → Task 2 (`test_category_mapping`).
5. A sidebar filter combination with zero valid stops (e.g. Fernverkehr at a small station) must render the placeholder "Keine Daten für diese Auswahl", never a traceback or a division by zero → Task 6 (`test_kpis_on_empty_frame`) and Task 7 (placeholder helper used by every render).
6. `prev_dep_delay` must come from the same day's ride, from position − 1 exactly, and only from a reported departure → Task 2 (`test_prev_dep_delay_uses_day_ride_and_reported_departure`).
7. Rows planned outside the file month or before 2025-11-03 must not reach the interim file; the label-class totals over the window must equal notebook 03 → Task 2 (`test_window_and_boundary_rows`) and Task 5 Step 6.

8. Hour slider with a month filter: the hourly values cover the whole year, so the map must say so ("Stundenwerte: ganzes Jahr") whenever an hour is shown and months are filtered → Task 10 Step 5 check 3 (payload flag `months_filtered`).
9. Small stations and rare hours must not be coloured like solid results: values from fewer than 20 valid stops become `None` and draw grey → Task 9 (`test_points_merge_evas_and_drop_unplaceable`, `test_hours_complete_and_payload_json`).
10. A station with several EVAs (Hamburg Hbf) must appear once with summed measures, and EVAs without coordinates must not break the map → Task 9 (`test_points_merge_evas_and_drop_unplaceable`), Task 17 (`test_stretch_payload_pools_and_filters`).
11. No internet in the local run: the map shows a notice and still draws stations; the rest of the app works → Task 10 Step 5 check 6.
12. Stretch gain must come only from reported delays at both ends; plan copies, stale forecasts, cancellations, additional stops and position gaps never create a gain → Task 17 (`test_stretch_gain_from_reported_values`).

---

### Task 1: Project setup, schema check, input files

**Files:**
- Modify: `pyproject.toml` (dev group), `.gitignore`, `README.md`
- Create: `etl/__init__.py`, `etl/schema.py`, `tests/__init__.py`, `tests/conftest.py`, `tests/test_schema.py`

**Interfaces:**
- Produces: `etl.schema.EXPECTED_COLUMNS: dict[str, str]` (column → DuckDB type as listed in Data facts); `etl.schema.EXPECTED_CHANGE_COLUMNS: dict[str, str]` (only the change-file columns the label port reads: `id`, `snapshot_timestamp`, the four arrival/departure `change_time`/`cancellation_time` columns, the four `planned_status`/`change_status` columns, `train_label_type`, and the five `replaced_train_*` columns); `etl.schema.check_schema(path: Path, expected: dict[str, str] = EXPECTED_COLUMNS) -> list[str]` (empty list = OK; otherwise strings `"missing: <col>"`, `"type: <col> expected <t> got <u>"`); `python -m etl.schema [--change] <parquet>...` prints one line per file and exits 1 on any problem (`--change` checks against `EXPECTED_CHANGE_COLUMNS`).
- Produces: `tests/conftest.py` fixtures `raw_month(tmp_path) -> Path` and `raw_change(tmp_path) -> Path`, both for month **2026-01**. `raw_month` has the exact raw schema (pyarrow, `timestamp[ns]`). Every row has `id = <train_line_ride_id>-<YYMMDDHHMM of the ride's first planned time>-<train_line_station_num>`, an eva from {`08000284` (Nürnberg, Bayern), `08089028` (Berlin Ostkreuz), `08099999` (unmatched)}, `time` = departure change, else arrival change, else planned time (never NULL), and `has_plan_record` true unless stated. `raw_change` has the `EXPECTED_CHANGE_COLUMNS` (all NULL unless stated); a snapshot row copies `id`, `arrival_change_time` and `departure_change_time` from its raw row. Rows (times Berlin local unless marked UTC):

| # | Row in `raw_month` | Snapshot in `raw_change` (UTC) | Expected |
|---|---|---|---|
| 1 | ride `R1` (`RE`, line `10`, destination `Frankfurt (Main) Hbf`) on 2026-01-01 (Thursday, Neujahr), pos 1 origin: departure planned 08:00, change 08:03 | 2026-01-01 08:00 | T4; dep_delay 3, arr_delay NULL |
| 2 | R1 2026-01-01 pos 2: arrival 08:20/08:30, departure 08:21/08:31 | 2026-01-01 08:00 | K; arr_delay 10, delayed, prev_dep_delay 3 |
| 3 | R1 2026-01-01 pos 3: arrival 08:40/08:40, `arrival_is_canceled` true, `delay_in_min` 0 | 2026-01-01 08:00 | T3; arr_delay NULL, canceled |
| 4 | R1 2026-01-01 pos 101, `is_additional_stop` true: arrival 08:50/08:52 | 2026-01-01 08:00 | K; arr_delay 2, prev_dep_delay NULL |
| 5 | R1 2026-01-02 pos 1 origin: departure 08:00/08:00 | 2026-01-02 07:50 | T4; dep_delay 0 |
| 6 | R1 2026-01-02 pos 2: arrival 08:20/08:20, departure 08:21/08:21 (plan copied in) | none | R2; arr_delay and dep_delay NULL, prev_dep_delay 0 |
| 7 | R1 2026-01-02 pos 3: arrival 08:40/08:45 | 2026-01-02 07:30 (08:30 Berlin, before 08:45) | T5; arr_delay NULL, prev_dep_delay NULL |
| 8 | `ICE` (line NULL, train_number `123`) at `08000284` on 2026-01-06 (Heilige Drei Könige, Bayern only): arrival 17:05/17:04 | 2026-01-06 17:00 | K; arr_delay −1, is_holiday true |
| 9 | `HLB` at `08089028` on 2026-01-06: arrival 09:00/09:02 | 2026-01-06 09:00 | K; arr_delay 2, is_holiday false |
| 10 | `RE` (line NULL, train_number `4711`, destination NULL) at `08099999` on 2026-01-10: arrival 12:00/10:50 | 2026-01-10 12:00 | R3; arr_delay NULL |
| 11 | `S` origin stop at `08089028` on 2026-01-07: departure 07:00/07:01 | 2026-01-07 07:00 | T4 |
| 12 | `Bus` origin stop at `08099999` on 2026-01-07: departure 07:00/07:00 | none | T1; all delays NULL |
| 13 | `train_type` NULL, `has_plan_record` false, all four plan/change timestamps NULL, `time` 2026-01-08 12:00, eva `08099999` | none | R1; in the interim file, not in the `stops` view |
| 14 | `RE` at `08099999` planned 2025-12-31 23:50 (boundary day) | none | dropped by the window rule |
| 15 | `RE` at `08099999` planned 2026-02-01 00:10 (boundary day) | none | dropped by the window rule |

Rows 8–15 are single-stop rides with their own ride id and `train_line_station_num` 1. Totals for the `stops` view: 12 stops, 4 valid (rows 2, 4, 8, 9; `sum_delay` 13), 1 delayed, 1 cancelled. Collector runs in `raw_change`: 6.

- [ ] **Step 1: Add dev tooling and pytest config**

In `pyproject.toml` add `"pytest>=8"` and `"httpx>=0.27"` to `[dependency-groups] dev`, and add `[tool.pytest.ini_options]` with `pythonpath = [".", "app"]` and `testpaths = ["tests"]`. Add `data/interim/` to `.gitignore`. Run `uv sync --all-groups`.

- [ ] **Step 2: Write the failing schema tests**

```python
# tests/test_schema.py
from etl.schema import EXPECTED_COLUMNS, check_schema

def test_expected_columns_count():
    assert len(EXPECTED_COLUMNS) == 23
    assert EXPECTED_COLUMNS["delay_in_min"] == "INTEGER"
    assert EXPECTED_COLUMNS["arrival_planned_time"] == "TIMESTAMP_NS"

def test_fixture_passes_schema_check(raw_month, raw_change):
    from etl.schema import EXPECTED_CHANGE_COLUMNS
    assert check_schema(raw_month) == []
    assert check_schema(raw_change, EXPECTED_CHANGE_COLUMNS) == []

def test_missing_column_is_reported(raw_month, tmp_path):
    import duckdb
    broken = tmp_path / "broken.parquet"
    duckdb.sql(f"copy (select * exclude (eva) from '{raw_month.as_posix()}') to '{broken.as_posix()}'")
    assert "missing: eva" in check_schema(broken)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_schema.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'etl.schema'` (conftest must already import cleanly).

- [ ] **Step 4: Implement `etl/schema.py` and `tests/conftest.py`**

`check_schema` uses `duckdb.sql(f"describe select * from '{path.as_posix()}'")`. Extra columns are allowed and ignored. The `__main__` block loops over `sys.argv[1:]`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_schema.py -v`
Expected: 3 passed.

- [ ] **Step 6: Commit**

The branch is already `main`. The baseline commit must exist (`git log` not empty); if it does not, stop and ask Tobias.

```bash
git add .gitignore pyproject.toml uv.lock etl tests
git commit -m "chore: dev tooling and raw schema check"
```

- [ ] **Step 7: Document the downloads in the README**

All inputs are already in `data/raw/`. Add the commands that recreate them to the README section "Daten neu aufbereiten":

```bash
uv run hf download piebro/deutsche-bahn-data --repo-type dataset --include "monthly_processed_data/data-2025-1[12].parquet" --include "monthly_processed_data/data-2026-*.parquet" --include "monthly_processed_data_change/data-2025-1[12].parquet" --include "monthly_processed_data_change/data-2026-*.parquet" --local-dir data/raw
curl -L -o data/raw/db-stations-full.ndjson https://unpkg.com/db-stations@5.0.2/full.ndjson
```

- [ ] **Step 8: Check all 24 input files**

Run: `uv run python -m etl.schema data/raw/monthly_processed_data/data-2025-1[12].parquet data/raw/monthly_processed_data/data-2026-*.parquet && uv run python -m etl.schema --change data/raw/monthly_processed_data_change/data-2025-1[12].parquet data/raw/monthly_processed_data_change/data-2026-*.parquet`
Expected: 24 lines ending in `OK`, exit code 0. Notebook 02 already showed identical schemas for the monthly files; if a change file differs, record it in Data facts and widen `EXPECTED_CHANGE_COLUMNS` before Task 2.

- [ ] **Step 9: Commit**

```bash
git add README.md etl/schema.py
git commit -m "feat(etl): schema check over all raw months"
```

### Task 2: Per-month transform with label classes (raw + change → interim)

**Files:**
- Create: `etl/transform.py`, `etl/labels.py`
- Test: `tests/test_transform.py`

**Interfaces:**
- Produces: `FERNVERKEHR: frozenset[str] = {"ICE","IC","EC","ECE","IR","RJ","RJX","NJ","EN","TGV","FLX","D","EUR"}`, `BUS: frozenset[str] = {"BUS","SEV","BSV","BV","BVS"}`, `CATEGORIES = ["Fernverkehr","Regionalverkehr","S-Bahn","Bus/SEV"]`.
- Produces: `category_sql(col: str = "train_type") -> str` (DuckDB CASE on `upper(col)`: NULL → NULL; FERNVERKEHR → Fernverkehr; `'S'` or regex `^S[0-9]+$` → S-Bahn; BUS → Bus/SEV; else Regionalverkehr).
- Produces in `etl/labels.py` (port of notebook 03 §2–3): `PASSES_SQL: str`; `reduce_changes(con, change_path: Path, table: str = "per_id") -> None` (one row per id: `chosen_snap` = newest Berlin-local snapshot that passes, `chosen_act`/`chosen_dct` via `arg_max_null(..., snap)` over passing snapshots); `source_sql(kind: str) -> str` (`'A'` reported, `'B'` forecast, `'C'` plan copy, NULL when cancelled or no planned time of that kind); `LABEL_CLASS_SQL: str` (the class codes of Global Constraints, in that order); `collector_runs(change_paths: list[Path]) -> pd.DataFrame` (the `collector_runs` bundle table).
- Produces: `holiday_dates(years: Iterable[int]) -> list[datetime.date]` (nationwide `holidays.country_holidays("DE", years=years)`); `STATE_CODES: dict[str, str]` mapping the 16 `holidays` subdivision codes to the state names used by db-stations (`{"BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg", "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen", "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein", "TH": "Thüringen"}`); `holiday_table(years: Iterable[int]) -> pd.DataFrame` with columns `date`, `federal_state` (one row per state holiday incl. the nationwide ones, from `holidays.country_holidays("DE", subdiv=code, years=years)` per code).
- Produces: `build_interim(raw_path: Path, change_path: Path, out_path: Path, month: str, holidays: list[datetime.date]) -> int` (rows written). Rows: the window rule of Global Constraints. Interim columns: id, eva, station_name, train_type, train_category (NULL for R1), line_key, ride_id (raw `train_line_ride_id`), ride_key, route_pos (SMALLINT), time, planned_ts (`coalesce(arrival_planned_time, departure_planned_time, time)`), date (DATE of planned_ts), month (the parameter), hour (TINYINT of planned_ts), weekday (TINYINT `isodow(planned_ts)`), is_holiday_national, label_class, arr_delay (SMALLINT), dep_delay (SMALLINT), delayed (BOOLEAN), canceled, prev_dep_delay (SMALLINT), all four per Global Constraints, is_replacement, is_additional, has_plan_record. Written with `COPY ... TO ... (FORMAT parquet, COMPRESSION zstd)`. Set `preserve_insertion_order = false` on the connection.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_transform.py
import datetime as dt
import duckdb
import pandas as pd
from etl.labels import collector_runs
from etl.transform import STATE_CODES, build_interim, category_sql, holiday_dates, holiday_table

def interim(raw_month, raw_change, tmp_path) -> pd.DataFrame:
    out = tmp_path / "stops-2026-01.parquet"
    build_interim(raw_month, raw_change, out, "2026-01", holiday_dates([2026]))
    return duckdb.sql(f"select * from '{out.as_posix()}' order by ride_key, route_pos").df()

def stop(df, ride_key, pos):
    return df[(df.ride_key == ride_key) & (df.route_pos == pos)].iloc[0]

def test_origin_stop_has_null_delay(raw_month, raw_change, tmp_path):
    origin = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 1)
    assert pd.isna(origin.arr_delay) and pd.isna(origin.delayed) and origin.dep_delay == 3 and origin.label_class == "T4"

def test_arrival_delay_and_prev_departure_delay(raw_month, raw_change, tmp_path):
    second = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 2)
    assert second.arr_delay == 10 and second.delayed and second.prev_dep_delay == 3 and second.label_class == "K"
    assert second.hour == 8 and second.weekday == 4 and second.is_holiday_national  # 2026-01-01 is a Thursday

def test_canceled_stop_is_not_punctual(raw_month, raw_change, tmp_path):
    third = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 3)
    assert third.canceled and pd.isna(third.arr_delay) and pd.isna(third.delayed) and third.label_class == "T3"

def test_label_classes_null_unreported_delays(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    copy, stale = stop(df, "R1-2601020800", 2), stop(df, "R1-2601020800", 3)
    assert copy.label_class == "R2" and pd.isna(copy.arr_delay) and pd.isna(copy.dep_delay)
    assert stale.label_class == "T5" and pd.isna(stale.arr_delay)
    assert df.groupby("label_class").size().to_dict() == {"K": 4, "R1": 1, "R2": 1, "R3": 1, "T1": 1, "T3": 1, "T4": 3, "T5": 1}
    bus = df[df.train_category == "Bus/SEV"]
    assert len(bus) == 1 and bus.arr_delay.isna().all() and bus.dep_delay.isna().all()

def test_prev_dep_delay_uses_day_ride_and_reported_departure(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert stop(df, "R1-2601020800", 2).prev_dep_delay == 0      # day 2's own origin, not day 1's 3
    assert pd.isna(stop(df, "R1-2601020800", 3).prev_dep_delay)  # previous departure is a plan copy
    extra = stop(df, "R1-2601010800", 101)
    assert extra.arr_delay == 2 and pd.isna(extra.prev_dep_delay)

def test_window_and_boundary_rows(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert len(df) == 13 and df.train_category.isna().sum() == 1  # rows 14 and 15 dropped, R1 kept
    assert df.planned_ts.between(pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-31 23:59")).all()

def test_category_mapping():
    df = pd.DataFrame({"train_type": ["ICE", "HLB", "S", "s41", "Bus", "SEV", "RE", "ÖBA", None]})
    got = duckdb.sql(f"select {category_sql()} as c from df").df()["c"].tolist()
    assert got[:8] == ["Fernverkehr", "Regionalverkehr", "S-Bahn", "S-Bahn", "Bus/SEV", "Bus/SEV", "Regionalverkehr", "Regionalverkehr"]
    assert pd.isna(got[8])

def test_line_key_and_types(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert df.query("ride_id == 'R1'").line_key.iloc[0] == "RE 10 -> Frankfurt (Main) Hbf"
    assert str(df.arr_delay.dtype) in ("Int16", "int16", "float64")  # SMALLINT with NULLs
    assert (df.month == "2026-01").all() and df.eva.str.len().eq(8).all()

def test_holidays_national_and_state():
    assert dt.date(2026, 10, 3) in holiday_dates([2026])
    assert dt.date(2026, 1, 6) not in holiday_dates([2026])  # Heilige Drei Könige is regional
    t = holiday_table([2026])
    assert len(STATE_CODES) == 16 and set(t.federal_state) == set(STATE_CODES.values())
    assert ("2026-01-06", "Bayern") in set(zip(t.date.astype(str), t.federal_state))
    assert ("2026-01-06", "Berlin") not in set(zip(t.date.astype(str), t.federal_state))

def test_collector_runs(raw_change):
    runs = collector_runs([raw_change])
    assert len(runs) == 6 and runs.run_start.iloc[0] == pd.Timestamp("2026-01-01 09:00")  # UTC 08:00 -> Berlin
    assert runs.gap_h.iloc[0] == 23.5 and pd.isna(runs.gap_h.iloc[-1])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_transform.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'etl.transform'`.

- [ ] **Step 3: Implement `etl/transform.py`**

Port the connection setup (`LOAD icu` for time zones, memory limit, spill directory) from notebook 03 cell 1 and `PASSES`, the `per_id` reduction, the source expressions and `LABEL_CLASS` from cells 5, 9 and 10 into `etl/labels.py`; do not re-derive them. Register the holiday list as a DuckDB table (`con.register("holidays", pd.DataFrame({"date": ...}))`) and left join on `date`. The early-arrival ICE row must yield `arr_delay = -1` (no clipping in the ETL). Set `memory_limit` and a `temp_directory` under `data/interim/tmp` on the connection; the real months need them.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_transform.py -v`
Expected: 10 passed.

- [ ] **Step 5: Smoke-run on the real October files and record timing**

Run: `uv run python -c "from pathlib import Path; from etl.transform import *; print(build_interim(Path('data/raw/monthly_processed_data/data-2026-10.parquet'), Path('data/raw/monthly_processed_data_change/data-2026-10.parquet'), Path('data/interim/stops-2026-10.parquet'), '2026-10', holiday_dates([2026])))"`
Expected: about 4 minutes. Then `uv run python -c "import duckdb; print(duckdb.sql(\"select label_class, count(*) n, avg(arr_delay) mean from 'data/interim/stops-2026-10.parquet' group by 1 order by 1\"))"` shows all eleven classes. October is the worst month: among rail rows with an arrival label, stale forecasts are 4.29 % and plan copies 3.84 % (notebook 03 cell 12), so R2 plus T5 come to about 8 %. The exact cross-check against notebook 03 runs over all months in Task 5 Step 6.

- [ ] **Step 6: Commit**

```bash
git add etl/transform.py etl/labels.py tests/test_transform.py tests/conftest.py
git commit -m "feat(etl): per-month transform with label classes, ride key, categories, holidays"
```

### Task 3: Station coordinates and station table

**Files:**
- Create: `etl/stations.py`
- Test: `tests/test_stations.py`, fixture `stations_ndjson(tmp_path) -> Path` in `tests/conftest.py`

**Interfaces:**
- Produces: `load_station_index(ndjson_path: Path) -> pd.DataFrame` with columns `eva_key` (int64; one row per `id` and per entry of `additionalIds`), `name`, `lat`, `lon`, `category` (Int8), `federal_state`; read with `duckdb.read_ndjson(path, maximum_object_size=4_000_000)`; duplicates on `eva_key` keep the first.
- Produces: `build_stations(interim_glob: str, index: pd.DataFrame, n_major: int = 100) -> pd.DataFrame` with the `stations` bundle columns (eva, name, lat, lon, category, federal_state, n_stops, is_major, matched), computed over interim rows with `label_class <> 'R1'`. `name` is the most frequent `station_name` in the interim data (not the db-stations name); `is_major` = top `n_major` by `n_stops`; join via `cast(eva as bigint) = eva_key`.
- Fixture `stations_ndjson`: two records, `{"id":"8011162","additionalIds":["8089028"],"name":"Ostkreuz","location":{"latitude":52.503037,"longitude":13.469105},"category":2,"federalState":"Berlin"}` and `{"id":"8000284","additionalIds":[],"name":"Nürnberg Hbf","location":{"latitude":49.4456,"longitude":11.0823},"category":1,"federalState":"Bayern"}`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_stations.py
import pandas as pd
from etl.stations import build_stations, load_station_index
from etl.transform import build_interim, holiday_dates

def test_index_has_additional_ids(stations_ndjson):
    idx = load_station_index(stations_ndjson)
    assert set(idx.eva_key) == {8011162, 8089028, 8000284}
    assert idx.set_index("eva_key").loc[8089028, "lat"] == 52.503037

def test_eva_join_uses_id_and_additional_ids(raw_month, raw_change, stations_ndjson, tmp_path):
    build_interim(raw_month, raw_change, tmp_path / "stops-2026-01.parquet", "2026-01", holiday_dates([2026]))
    st = build_stations((tmp_path / "stops-*.parquet").as_posix(), load_station_index(stations_ndjson), n_major=2)
    by = st.set_index("eva")
    assert by.loc["08089028", "matched"] and by.loc["08089028", "lat"] == 52.503037
    assert by.loc["08000284", "category"] == 1 and by.loc["08000284", "federal_state"] == "Bayern"
    assert not by.loc["08099999", "matched"] and pd.isna(by.loc["08099999", "lat"])
    assert st.is_major.sum() == 2 and st.eva.str.len().eq(8).all()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_stations.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'etl.stations'`.

- [ ] **Step 3: Implement `etl/stations.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_stations.py -v`
Expected: 2 passed.

- [ ] **Step 5: Check real coverage on the October interim file**

Run (stations count may be a few lower than 5,295 now that R1 and boundary rows are gone): `uv run python -c "from etl.stations import *; st = build_stations('data/interim/stops-2026-10.parquet', load_station_index(__import__('pathlib').Path('data/raw/db-stations-full.ndjson'))); print(len(st), st.matched.mean(), st[~st.matched].n_stops.sum() / st.n_stops.sum()); print(st[~st.matched].nlargest(5, 'n_stops'))"`
Expected: 5295 stations, matched share ≈ 0.995, unmatched stop share ≈ 0.004, Ottensen at the top of the unmatched list.

- [ ] **Step 6: Commit**

```bash
git add etl/stations.py tests/test_stations.py tests/conftest.py
git commit -m "feat(etl): station table with db-stations coordinates"
```

### Task 4: Aggregate tables and stop sample

**Files:**
- Create: `etl/aggregate.py`
- Test: `tests/test_aggregate.py`

**Interfaces:**
- Consumes: interim files (Task 2), `build_stations` output (Task 3).
- Produces: `register(con: duckdb.DuckDBPyConnection, interim_glob: str, stations: pd.DataFrame, holidays_by_state: pd.DataFrame) -> None` creating views `interim` (all interim rows, including R1) and `stops` (interim rows with `label_class <> 'R1'`, left-joined with `stations` on eva, adding `is_major`, `station_category` and `federal_state`, then left-joined with `holidays_by_state` on (`date`, `federal_state`); `is_holiday = is_holiday_national OR holiday row present`) and `stations`.
- Produces one function per bundle table, each `(con) -> pd.DataFrame` with exactly the columns of the Bundle schema: `agg_station_month_type`, `agg_station_hour`, `agg_major_hour_weekday_type`, `agg_hour_weekday_type`, `agg_daily_type`, `agg_line_route(con, min_stops: int = 6000)`, `agg_line_kpi(con, min_stops: int = 6000)`, `agg_station_kpi`, `data_quality(con, months: list[str])` (reads the `interim` view for `n_untyped`), `dq_daily(con)`, `stops_sample(con, months: list[str], per_month: int = 50000)`. `collector_runs` comes from `etl.labels`.
- Produces: `MEASURES_SQL: str` = `"count(*) as n_stops, count(arr_delay) as n_valid, coalesce(sum(arr_delay), 0) as sum_delay, count_if(delayed) as n_delayed, count_if(canceled) as n_canceled"` reused by every aggregate.
- `data_quality`: `hours_with_data = count(distinct date_trunc('hour', time))`, `hours_expected = window days in month × 24`, label counts as in the Bundle schema, `n_duplicate_ids = count(*) - count(distinct id)`, `n_no_plan = count_if(not has_plan_record)`, `n_no_arrival = count_if(arr_delay is null and not canceled)`.
- `stops_sample`: per month `select ... from stops where month = ? order by hash(id) limit per_month`, concatenated; `p50_delay`/`p90_delay` use `quantile_cont(arr_delay, 0.5)` / `0.9`.
- `agg_line_route`: only `route_pos < 100`; station_name per (line_key, route_pos) = `mode(station_name)`; lines selected by `having count(*) >= min_stops` over the whole period; output ordered by `line_key, route_pos`; `agg_line_kpi.delay_gain` = mean arr_delay at `max(route_pos)` minus at `route_pos = 2` (NULL if either side has `n_valid < 30`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_aggregate.py
import duckdb
import pandas as pd
import pytest
from etl import aggregate as ag
from etl.stations import build_stations, load_station_index
from etl.transform import build_interim, holiday_dates, holiday_table

@pytest.fixture
def con(raw_month, raw_change, stations_ndjson, tmp_path):
    build_interim(raw_month, raw_change, tmp_path / "stops-2026-01.parquet", "2026-01", holiday_dates([2026]))
    glob = (tmp_path / "stops-*.parquet").as_posix()
    st = build_stations(glob, load_station_index(stations_ndjson), n_major=2)
    c = duckdb.connect()
    ag.register(c, glob, st, holiday_table([2026]))
    return c

def test_state_holiday_applies_by_station(con):
    df = con.sql("select eva, is_holiday, is_holiday_national from stops where date = date '2026-01-06'").df().set_index("eva")
    assert bool(df.loc["08000284", "is_holiday"]) and not bool(df.loc["08089028", "is_holiday"])  # Bayern vs Berlin
    assert not df.is_holiday_national.any()

def test_station_month_measures_are_additive(con):
    df = ag.agg_station_month_type(con)
    tot = df[["n_stops", "n_valid", "n_delayed", "n_canceled"]].sum()
    assert tot.n_stops == 12 and tot.n_valid == 4 and tot.n_delayed == 1 and tot.n_canceled == 1
    assert df.sum_delay.sum() == 13
    assert set(df.columns) == {"eva", "month", "train_category", "n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"}

def test_line_route_threshold_and_mode_station(con):
    assert ag.agg_line_route(con, min_stops=100).empty
    route = ag.agg_line_route(con, min_stops=3)
    assert route.line_key.unique().tolist() == ["RE 10 -> Frankfurt (Main) Hbf"]
    assert route.route_pos.tolist() == [1, 2, 3] and {"p50_delay", "p90_delay"} <= set(route.columns)  # pos 101 excluded

def test_data_quality_counts(con):
    dq = ag.data_quality(con, ["2026-01"]).iloc[0]
    assert dq.hours_expected == 31 * 24 and dq.n_canceled == 1 and dq.n_duplicate_ids == 0
    assert dq.n_untyped == 1 and dq.n_plan_copy == 1 and dq.n_stale == 1

def test_dq_daily(con):
    day = ag.dq_daily(con).set_index("date").loc[pd.Timestamp("2026-01-02")]
    assert day.n_arr_labels == 2 and day.n_plan_copy == 1 and day.n_stale == 1

def test_stops_sample_is_capped_and_deterministic(con):
    a = ag.stops_sample(con, ["2026-01"], per_month=5)
    b = ag.stops_sample(con, ["2026-01"], per_month=5)
    assert len(a) == 5 and a.id.tolist() == b.id.tolist()
    assert {"is_major", "station_category", "prev_dep_delay", "line_key", "label_class"} <= set(a.columns)

def test_every_table_has_bundle_columns(con):
    assert set(ag.agg_station_hour(con).columns) == {"eva", "hour", "n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"}
    assert set(ag.agg_daily_type(con).columns) >= {"date", "month", "weekday", "is_holiday_national", "train_category", "n_valid"}
    assert set(ag.agg_station_kpi(con).columns) >= {"eva", "name", "is_major", "category", "p50_delay", "p90_delay"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_aggregate.py -v`
Expected: FAIL with `ImportError` on `etl.aggregate`.

- [ ] **Step 3: Implement `etl/aggregate.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_aggregate.py -v`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add etl/aggregate.py tests/test_aggregate.py
git commit -m "feat(etl): aggregate tables and deterministic stop sample"
```

### Task 5: Build CLI, size check, real bundle

**Files:**
- Create: `etl/build.py`, `data/processed/*.parquet`, `data/processed/manifest.json`
- Modify: `README.md` (ETL section), `.gitignore` (remove `data/processed/.gitkeep` need)
- Test: `tests/test_build.py`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces: `write_bundle(tables: dict[str, pd.DataFrame], out_dir: Path) -> dict[str, int]` (bytes per written parquet, zstd, `pyarrow` writer); `check_bundle(out_dir: Path, max_file: int = 25 * 1024 * 1024, max_total: int = 50_000_000) -> list[str]` (problems; empty = OK); `write_manifest(out_dir: Path, months: list[str], rows_raw: int, sizes: dict[str, int], rows: dict[str, int], unmatched: dict, label_classes: dict[str, int] | None = None) -> None`; `main(argv: list[str] | None = None) -> int`.
- CLI: `uv run python -m etl.build --raw data/raw/monthly_processed_data --changes data/raw/monthly_processed_data_change --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10 [--skip-interim]`. `--months` takes first and last month inclusive; `--skip-interim` reuses existing interim files. The run prints per-month row counts, each table's rows and bytes, and the `check_bundle` result, exit 1 on problems.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_build.py
import json
import pandas as pd
from etl.build import check_bundle, write_bundle, write_manifest

def test_write_and_check_bundle(tmp_path):
    sizes = write_bundle({"t1": pd.DataFrame({"a": range(1000)})}, tmp_path)
    assert (tmp_path / "t1.parquet").exists() and sizes["t1"] > 0
    assert check_bundle(tmp_path) == []
    assert check_bundle(tmp_path, max_file=10) == [f"t1.parquet exceeds 10 bytes ({sizes['t1']})"]

def test_manifest(tmp_path):
    write_manifest(tmp_path, ["2025-11", "2025-12"], 10, {"t1": 5}, {"t1": 3}, {"count": 1, "stops": 2})
    m = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert m["months"] == ["2025-11", "2025-12"] and m["tables"]["t1"] == {"rows": 3, "bytes": 5}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_build.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'etl.build'`.

- [ ] **Step 3: Implement `etl/build.py`**

`main` order: resolve months → `build_interim` per missing file with its change file (skip existing when `--skip-interim`) → `build_stations` → `register(con, glob, stations, holiday_table(years))` → every aggregate, `dq_daily` and `collector_runs` → `write_bundle` → `check_bundle` → `write_manifest` (with label-class totals from the interim files). Use one DuckDB connection with `SET preserve_insertion_order = false` and `SET temp_directory = '<interim>/tmp'`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_build.py -v`
Expected: 2 passed.

- [ ] **Step 5: Build the real bundle (requires the Task 1 download to be complete)**

Run: `uv run python -m etl.build --raw data/raw/monthly_processed_data --changes data/raw/monthly_processed_data_change --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10` (run in the background; expect 40–70 minutes, the label reduction dominates).
Expected: 12 interim files, 13 parquet tables + `manifest.json` in `data/processed/`, `check_bundle` OK, total well under 50 MB (estimate 12–20 MB). If `stops_sample.parquet` exceeds 20 MB, rerun with `per_month` lowered to 30,000 (expose `--sample-per-month`).

- [ ] **Step 6: Sanity-check the bundle against notebooks 02 and 03**

Run: `uv run python -c "import duckdb; print(duckdb.sql(\"select label_class, count(*) n from 'data/interim/stops-*.parquet' group by 1 order by 1\")); print(duckdb.sql(\"select month, n_stops, hours_with_data, hours_expected, n_plan_copy, n_stale from 'data/processed/data_quality.parquet' order by 1\")); print(duckdb.sql(\"select train_category, sum(n_valid) n, sum(sum_delay)/sum(n_valid) mean, sum(n_delayed)/sum(n_valid) share from 'data/processed/agg_station_month_type.parquet' group by 1\"))"`
Expected: the label-class counts equal the notebook 03 numbers in Data facts (2026-11-05/06) exactly, 178,426,050 rows in total; any difference is a bug in the port, so stop and compare with notebook 03 cell 9 before continuing. 12 months, November with `hours_expected` 672; `n_planless_hours` per month matches notebook 02 cell 18 for the months inside the window (July 2026: 102, the README's lost hours; November may be lower because 1–2 November are outside the window); `hours_expected − hours_with_data` stays small (notebook 02: 30 thin or empty hours in the whole window); Fernverkehr mean delay clearly above S-Bahn; Bus/SEV has `n_valid` 0; no rail category missing.

- [ ] **Step 7: Commit the bundle**

```bash
git add etl/build.py tests/test_build.py README.md data/processed
git commit -m "feat(etl): build CLI and committed data bundle 2025-11-03..2026-10-31"
```

### Task 6: App data loader and filter helpers

**Files:**
- Create: `app/loader.py`, `app/requirements.txt`
- Test: `tests/test_loader.py`, fixture `bundle_dir(tmp_path, raw_month, raw_change, stations_ndjson) -> Path` in `tests/conftest.py` (runs the Task 2–5 pipeline on the fixtures, including `dq_daily` and `collector_runs`, with `min_stops=3`, `per_month=5`, `n_major=2` and `write_bundle` + `write_manifest`)

**Interfaces:**
- Produces: `TABLES: list[str]` (the 13 parquet table names), `CATEGORIES`, `DELAY_THRESHOLD = 6`, `WEEKDAY_LABELS = ["Mo","Di","Mi","Do","Fr","Sa","So"]`.
- Produces: `is_browser() -> bool`; `processed_dir() -> Path`; `base_url() -> str` (browser only); `async def load_bundle(source: Path | None = None) -> dict[str, pd.DataFrame | dict]` (keys = TABLES plus `"manifest"`; `source=None` means auto: disk locally, pyfetch in the browser); `read_parquet_bytes(b: bytes) -> pd.DataFrame`.
- Produces: `filter_frame(df: pd.DataFrame, months: list[str] | None, categories: list[str] | None) -> pd.DataFrame` (filters only on columns present); `add_ratios(df: pd.DataFrame) -> pd.DataFrame` (row-wise `mean_delay`, `share_delayed`, `share_canceled` from the measure columns, NaN when the denominator is 0, other columns such as `p50_delay` kept); `ratios(df: pd.DataFrame, by: list[str]) -> pd.DataFrame` (groupby-sum of the measure columns, then `add_ratios`); `kpis(df: pd.DataFrame) -> dict[str, float]` with keys `n_stops`, `n_valid`, `mean_delay`, `share_delayed`, `share_punctual` (= 1 − share_delayed), `share_canceled` (NaN-safe); `fmt_pct(x: float) -> str` → `"83,4 %"` or `"–"` for NaN; `fmt_min(x: float) -> str` → `"3,2 min"`.
- `app/requirements.txt` content (Shinylive runtime packages): `pandas`, `duckdb`, `pyarrow`, `scikit-learn`, `plotly`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_loader.py
import asyncio
import math
import pandas as pd
from loader import TABLES, add_ratios, filter_frame, fmt_pct, kpis, load_bundle, ratios

def test_load_bundle_from_disk(bundle_dir):
    b = asyncio.run(load_bundle(source=bundle_dir))
    assert set(b) == set(TABLES) | {"manifest"}
    assert b["manifest"]["months"] == ["2026-01"] and len(b["stations"]) == 3

def test_filter_frame_ignores_missing_columns():
    df = pd.DataFrame({"month": ["2025-11", "2025-12"], "n_valid": [1, 2]})
    assert filter_frame(df, ["2025-12"], ["Fernverkehr"]).n_valid.tolist() == [2]

def test_ratios_and_kpis():
    df = pd.DataFrame({"g": ["a", "a", "b"], "n_stops": [2, 2, 1], "n_valid": [2, 2, 0], "sum_delay": [4, 8, 0], "n_delayed": [1, 1, 0], "n_canceled": [0, 1, 1], "p50_delay": [1, 2, 3]})
    r = ratios(df, ["g"]).set_index("g")
    assert r.loc["a", "mean_delay"] == 3 and r.loc["a", "share_delayed"] == 0.5 and math.isnan(r.loc["b", "mean_delay"])
    assert add_ratios(df).mean_delay.tolist()[:2] == [2.0, 4.0] and "p50_delay" in add_ratios(df).columns
    assert kpis(df)["share_punctual"] == 0.5

def test_kpis_on_empty_frame():
    k = kpis(pd.DataFrame(columns=["n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"]))
    assert k["n_stops"] == 0 and math.isnan(k["mean_delay"]) and fmt_pct(k["share_delayed"]) == "–"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_loader.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'loader'`.

- [ ] **Step 3: Implement `app/loader.py` and `app/requirements.txt`**

Browser branch (not unit-tested): `from pyodide.http import pyfetch` inside the function, fetch `base_url() + "/data/" + name + ".parquet"` for each table and `manifest.json` via `await r.bytes()` / `await r.string()`; raise `RuntimeError(f"Datei {name} nicht gefunden ({r.status})")` on non-200.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_loader.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add app/loader.py app/requirements.txt tests/test_loader.py tests/conftest.py
git commit -m "feat(app): bundle loader for disk and browser, filter helpers"
```

### Task 7: MapLibre spike (throwaway)

Not committed except the ledger rulings. Answers what the map component needs before Tasks 9–10 build on it (design §7 "Spike first").

**Files:**
- Create (scratchpad only): `<scratchpad>/spike-map/app.py`, `<scratchpad>/spike-map/www/map.js`, `<scratchpad>/spike-map/stations.json`
- Modify: `.superpowers/sdd/2026-11-04-zugverspaetung-eda-app/progress.md` (rulings)

**Interfaces:**
- Produces (as ledger rulings, read by Tasks 9–10): `MapLibre delivery` = `cdn` (`https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js` + `.css`) or `vendored` (`app/www/maplibre-gl.js` + `.css`); `Filter control` = `popover` (`ui.popover` inside `ui.nav_control()`) or the fallback the spike found working; payload timings for 5,368 stations.

- [ ] **Step 1: Build the minimal spike app**

Shiny Express, `page_opts(title="Spike", fillable=True, id="tabs")`, two `ui.nav_panel`s. Panel "Karte" holds `ui.div(id="map", style="height: 80vh")`. MapLibre 4.7.1 from unpkg in `ui.head_content`; `map.js` included with `ui.include_js`. Python reads `stations.json` (eva, name, lon, lat, n_stops from the real `stations` table, matched rows) and calls `await session.send_custom_message("map-stations", payload)` from a `@reactive.effect`. `map.js` buffers the payload until the map's `load` event, draws circles on the OpenFreeMap `positron` style and calls `Shiny.setInputValue("map_station", eva, {priority: "event"})` on click. A `@render.text` shows the last clicked station and the value of `input.cats()`. A `ui.nav_control()` holds `ui.popover(ui.input_action_button("f", "Filter"), ui.input_checkbox_group("cats", "Zugkategorie", ["A", "B", "C"], selected=["A", "B"]))`. `map.js` logs `console.time`/`timeEnd` around `setData`.

- [ ] **Step 2: Check the local run**

Run: `uv run shiny run <scratchpad>/spike-map/app.py --port 8010` (in the background), then the Playwright browser tool at 1440×900 (the built-in pane has no WebGL).
Expected: tiles and ~5,400 points render; clicking a point updates the text; note what `input.cats()` returns **before** the popover was opened (`('A', 'B')` or `None`) and after.

- [ ] **Step 3: Check the Shinylive export**

Run: `uv run shinylive export <scratchpad>/spike-map <scratchpad>/spike-site && uv run python -m http.server 8011 -d <scratchpad>/spike-site` (background), open it with the Playwright tool.
Expected: same three observations as Step 2; read the `setData` timing from the console.

- [ ] **Step 4: Try the vendored library**

Download `maplibre-gl.js` and `maplibre-gl.css` 4.7.1 from unpkg into the spike's `www/`, load them by relative path, repeat Steps 2–3, and note the size of the exported `app.json`. With the network blocked for `tiles.openfreemap.org` (Playwright route), check that points still draw on a background-only style.

- [ ] **Step 5: Record the rulings**

Rule: `vendored` if it works in both modes and grows `app.json` by less than 2 MB (the local run then shows stations offline), else `cdn`. Filter control: `popover` if inputs inside it work in both modes; the app treats a `None` input as the default anyway (Task 9). If custom messages or the click input fail in Shinylive, stop and ask Tobias (fallback is the plotly map, design §4). Append to the ledger, e.g. `Task 7: Ruling: MapLibre delivery = vendored — works local + Shinylive, app.json +0.9 MB — cost if wrong: offline local run shows no map`. Stop both servers.

### Task 8: Physical stations, large stations by category, hourly table per type

**Files:**
- Modify: `etl/stations.py`, `etl/aggregate.py`, `etl/build.py`, `app/loader.py`, `tests/conftest.py` (drop `n_major`), `README.md` (only if it names `agg_station_hour`)
- Test: `tests/test_stations.py`, `tests/test_aggregate.py`
- Rebuild: `data/processed/`

**Interfaces:**
- `load_station_index(ndjson_path) -> pd.DataFrame` gains column `station_id: str` (the record's `id`, for both id and additionalId keys).
- `build_stations(interim_glob: str, index: pd.DataFrame) -> pd.DataFrame` (no `n_major`): columns eva, station_id, name, lat, lon, category, federal_state, n_stops, is_major, matched. `station_id` = index `station_id`, or the EVA itself when unmatched. `is_major = category in (1, 2)`, False when unmatched.
- `agg_station_hour_type(con) -> pd.DataFrame`: eva, hour, train_category + measures, from `stops`. `agg_station_hour` is removed.
- `assemble_tables` and `app/loader.TABLES` name `agg_station_hour_type` instead of `agg_station_hour`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_stations.py: add to test_index_has_additional_ids
    assert idx.set_index("eva_key").loc[8089028, "station_id"] == "8011162"

# tests/test_stations.py: test_eva_join_uses_id_and_additional_ids, build_stations without n_major; replace the is_major line with
    assert by.loc["08089028", "station_id"] == "8011162" and by.loc["08099999", "station_id"] == "08099999"
    assert by.loc["08000284", "is_major"] and by.loc["08089028", "is_major"] and not by.loc["08099999", "is_major"]
    assert st.eva.str.len().eq(8).all()
```

```python
# tests/test_aggregate.py (fixture `con`: build_stations without n_major)
def test_station_hour_type(con):
    df = ag.agg_station_hour_type(con)
    assert set(df.columns) == {"eva", "hour", "train_category", "n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"}
    assert df.n_stops.sum() == 12
    row = df.set_index(["eva", "hour", "train_category"]).loc[("08000284", 8, "Regionalverkehr")]
    assert row.n_stops == 2 and row.n_valid == 1 and row.sum_delay == 10
```

Remove the `agg_station_hour` assertion from `test_every_table_has_bundle_columns`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_stations.py tests/test_aggregate.py -v`
Expected: FAIL (`KeyError: 'station_id'`, `AttributeError: ... agg_station_hour_type`, `TypeError` on `n_major` once the tests drop it).

- [ ] **Step 3: Implement the three changes and update `assemble_tables`, `TABLES` and the `bundle_dir` fixture**

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Rebuild the bundle from the existing interim files**

Run: `uv run python -m etl.build --raw data/raw/monthly_processed_data --changes data/raw/monthly_processed_data_change --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10 --skip-interim`, then delete the stale `data/processed/agg_station_hour.parquet` if the build left it.
Expected: `agg_station_hour_type` 220,821 rows (~2 MB); `stations.station_id` has 5,368 distinct values among matched rows (5,400 including the 32 unmatched EVAs); distinct `station_id` with `is_major` = 107; manifest label-class totals unchanged (178,426,050); size check passes.

- [ ] **Step 6: Commit**

```bash
git add etl/ app/loader.py tests/ data/processed/ README.md
git commit -m "feat(etl): physical station ids, large stations by DB category, hourly table per type"
```

### Task 9: App shell, look, global filters, map data

**Files:**
- Create: `app/app.py`, `app/charts.py`, `app/mapdata.py`, `app/www/style.css`
- Test: `tests/test_charts.py`, `tests/test_mapdata.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `loader` (Task 6), the Task 7 rulings, the Task 8 tables.
- Produces in `app/charts.py`: `CATEGORY_COLORS: dict[str, str]` (the four categories), `DELAY_SCALE: list[str]` (5 colours, light yellow → dark red), `GAIN_SCALE: list[str]` (5 colours, blue → neutral grey → dark red), `FONT_FAMILY = "Archivo, system-ui, sans-serif"`, `base_layout(fig: go.Figure, title: str | None = None) -> go.Figure` (`template="plotly_white"`, `FONT_FAMILY`, German separators `separators=",."`), `empty_figure(message: str = "Keine Daten für diese Auswahl") -> go.Figure`. Load the `dataviz` skill before fixing the colour values; start from the mockup's `#f8e6a6 #f2b553 #e2742c #bf3f1f #761616` (delay) and `#2f7f9e #9cc2d0 #c9ced4 #e8875a #8e1b1b` (gain).
- Produces in `app/mapdata.py` (pure pandas, no Shiny import): `MIN_VALID = 20`; `physical_stations(stations: pd.DataFrame) -> pd.DataFrame` (one row per `station_id` with coordinates: `name` of its EVA with the most `n_stops`, `lat`, `lon`, `is_major` = any); `station_points(stations, month_type: pd.DataFrame) -> pd.DataFrame` (month_type already filtered; columns station_id, name, lat, lon, is_major, the five measures, `mean_delay`, `share_delayed`, `share_canceled`; delay ratios NaN when `n_valid < MIN_VALID`, `share_canceled` NaN when `n_stops < MIN_VALID`; stations without stops in the frame dropped); `station_hours(stations, hour_type: pd.DataFrame) -> pd.DataFrame` (station_id × hour 0–23 complete for every station present in `hour_type`, summed over categories, same measures and NaN rule); `stations_payload(points, hours, months_filtered: bool) -> dict` with lists `id`, `name`, `lon`, `lat`, `major`, `n`, `nd` (n_delayed), `share`, `mean`, `canc`, and per station 24-value lists `h_share`, `h_mean`, `h_canc`, `h_n`, plus `months_filtered`; order = `points` order (`n_stops` descending); a station missing in `hours` gets 24 `None`; NaN becomes `None`; everything `json.dumps`-able.
- Produces in `app/app.py`: `ui.page_opts(title="Zugverspätungen explorieren", fillable=True, lang="de", id="tabs")`; panels in order Karte, Zeitmuster, Bahnhöfe & Linien, Zusammenhänge, Cluster, Datenqualität, Über (all but Karte hold `ui.p("Folgt.")`; Karte holds `ui.div(id="map-stage")` for Task 10); `ui.nav_spacer()` then the filter control from the Task 7 ruling with `ui.input_selectize("months", "Monate", choices=[], multiple=True)` (filled by `ui.update_selectize` once the bundle is loaded, all months selected) and `ui.input_checkbox_group("categories", "Zugkategorie", CATEGORIES, selected=CATEGORIES[:3])` plus the note "Bus/SEV: keine verlässlichen Verspätungsdaten" and the period from `manifest`; `bundle = reactive.value(None)` filled by `@reactive.effect async def _load()`; `tables()` = `req(bundle())`; `months_selected()` returns all bundle months when the input is `None` or empty-before-load, else the input; `categories_selected()` returns `CATEGORIES[:3]` when the input is `None`; `figure_or_placeholder(df, build)` as in the v1.0 plan (empty frame or `n_valid` sum 0 → `empty_figure()`). Head: Google Fonts link for Archivo (`wdth,wght@62..125,300..800`), `ui.include_css(.../www/style.css)`.
- `app/www/style.css`: tokens from the mockup (`--ink #1d2733`, `--ink-2 #4d5866`, `--ink-3 #8691a0`, `--paper #fff`, `--ballast #eef0f2`, `--rule #d8dde3`), Archivo for body, `font-variant-numeric: tabular-nums` and narrow width for figures, navbar styling. No DB red, no DB logo or typeface.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_charts.py
from charts import CATEGORY_COLORS, DELAY_SCALE, GAIN_SCALE, base_layout, empty_figure
from loader import CATEGORIES
import plotly.graph_objects as go

def test_palette():
    assert set(CATEGORY_COLORS) == set(CATEGORIES) and len(DELAY_SCALE) == 5 and len(GAIN_SCALE) == 5

def test_layout_helpers():
    assert "Keine Daten" in empty_figure().layout.annotations[0].text
    assert "Archivo" in base_layout(go.Figure()).layout.font.family
```

```python
# tests/test_mapdata.py
import json, math
import pandas as pd
from mapdata import MIN_VALID, physical_stations, station_hours, station_points, stations_payload

ST = pd.DataFrame({
    "eva": ["08000001", "08000002", "08000003", "08099999"],
    "station_id": ["8000001", "8000001", "8000003", "08099999"],
    "name": ["Hbf", "Hbf (S)", "Dorf", "Unbekannt"],
    "lat": [50.0, 50.0, 51.0, None], "lon": [8.0, 8.0, 9.0, None],
    "is_major": [True, True, False, False], "n_stops": [900, 100, 10, 50]})
MEAS = dict(n_stops=[60, 40, 10, 50], n_valid=[30, 20, 10, 40], sum_delay=[90, 20, 5, 40], n_delayed=[6, 4, 1, 8], n_canceled=[3, 1, 0, 0])
MT = pd.DataFrame({"eva": ST.eva, "month": "2026-01", "train_category": "Regionalverkehr", **MEAS})

def test_points_merge_evas_and_drop_unplaceable():
    p = station_points(ST, MT).set_index("station_id")
    assert list(p.index) == ["8000001", "8000003"]
    assert p.loc["8000001", "n_stops"] == 100 and p.loc["8000001", "name"] == "Hbf"
    assert p.loc["8000001", "mean_delay"] == 110 / 50
    assert math.isnan(p.loc["8000003", "share_delayed"])  # n_valid 10 < MIN_VALID

def test_hours_complete_and_payload_json():
    hrs = pd.DataFrame({"eva": ["08000001"], "hour": [17], "train_category": ["Regionalverkehr"], **{k: [v[0]] for k, v in MEAS.items()}})
    h = station_hours(ST, hrs)
    assert len(h[h.station_id == "8000001"]) == 24
    pl = stations_payload(station_points(ST, MT), h, months_filtered=False)
    assert pl["id"] == ["8000001", "8000003"] and len(pl["h_share"][0]) == 24
    assert pl["h_share"][0][17] == 0.2 and pl["h_share"][0][3] is None and pl["share"][1] is None
    json.dumps(pl)
```

```python
# tests/test_app.py
from pathlib import Path
from shiny.express import wrap_express_app
from starlette.testclient import TestClient

def test_app_serves_index():
    app = wrap_express_app(Path("app/app.py"))
    with TestClient(app) as client:
        r = client.get("/")
    assert r.status_code == 200 and "Zugverspätungen explorieren" in r.text and "Karte" in r.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_charts.py tests/test_mapdata.py tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError` for `charts`, `mapdata` and the missing `app/app.py`.

- [ ] **Step 3: Implement `app/charts.py`, `app/mapdata.py`, `app/www/style.css`, `app/app.py`**

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Run the app locally**

Create `.claude/launch.json` with `{"version":"0.0.1","configurations":[{"name":"app","runtimeExecutable":"uv","runtimeArgs":["run","shiny","run","app/app.py","--port","8000"],"port":8000}]}` (gitignore `.claude/`) and open it with `preview_start` name `app`.
Expected: seven tabs in the stated order, Archivo font, the filter control lists 12 months after loading and the four categories with Bus/SEV unticked; no traceback in `preview_logs`.

- [ ] **Step 6: Commit**

```bash
git add app/app.py app/charts.py app/mapdata.py app/www/style.css tests/test_charts.py tests/test_mapdata.py tests/test_app.py .gitignore
git commit -m "feat(app): app shell with global filters, look and map data payloads"
```

### Task 10: Map component and Karte tab

**Files:**
- Create: `app/www/map.js` (and `app/www/maplibre-gl.js`, `app/www/maplibre-gl.css` if Task 7 ruled `vendored`)
- Modify: `app/app.py`, `app/www/style.css`, `app/mapdata.py`
- Test: `tests/test_mapdata.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `station_points`, `station_hours`, `stations_payload` (Task 9), `kpis`, `fmt_pct`, `fmt_min` (Task 6), `DELAY_SCALE`.
- Produces in `app/mapdata.py`: `card_data(station_id: str, points: pd.DataFrame, hours: pd.DataFrame) -> dict | None` with keys `name`, `n_stops`, `is_major`, `share`, `mean`, `canc`, `bars` (24 values of `share_delayed` per hour, `None` where NaN); `None` for an unknown id.
- `map.js` is included with `ui.include_js(Path(__file__).parent / "www" / "map.js", method="inline")`.
- JavaScript contract (`map.js`): `Shiny.addCustomMessageHandler("map-stations", payload)` (buffered until the map's `load`); clicks set `Shiny.setInputValue("map_station", station_id, {priority: "event"})`; `Shiny.addCustomMessageHandler("map-select", {id})` highlights or clears (`id: null`) the selected station. Layer toggles, colour choice, scope, density weighting, hour slider and play run in JavaScript only; the view (center/zoom) never resets on new payloads.
- Produces in `app/app.py`: `selected_station = reactive.value(None)` (set from `input.map_station`, cleared by `input.close_card`), `profile_station = reactive.value(None)` (set by `input.open_profile`, read by Task 13), an effect sending `stations_payload` whenever `tables()`, `months_selected()` or `categories_selected()` change.
- Page (design §6, layout A): the map fills the Karte panel; floating panels: layers top left (Bahnhöfe with "Große Bahnhöfe | Alle", Strecken disabled until Task 17, Dichte with weight "Verkehr | Verspätungs-Hotspots", colour select "Anteil verspätet (ab 6 min) | Durchschnittliche Verspätung | Anteil ausgefallen" with legend), KPIs bottom left (Pünktlichkeit, Verspätung im Mittel, ausgefallen, period line "… Halte ab 6 min gelten als verspätet"), hour bar bottom centre (▶, slider 0–23, clock, toggle "Nach Stunde"/"Ganzer Tag", note "Stundenwerte: ganzes Jahr" shown when an hour is active and `months_filtered`), station card right (`@render.ui`, empty state "Klicke auf einen Bahnhof, um sein Profil zu sehen.", close button `close_card`, 24 bars coloured with `DELAY_SCALE`, `ui.input_action_button("open_profile", "Ganzes Profil öffnen")` which also calls `ui.update_navs("tabs", selected="Bahnhöfe & Linien")`).
- Map values (design §6, mockup): style `https://tiles.openfreemap.org/styles/positron`, place names `coalesce(name:de, name)`, railway layers from zoom 7 in `#6a737e` with width 0.6→1.4→3 at zoom 7/10/14; center `[10.45, 51.2]`, zoom 5.55, min 4.5, max 16; circle radius `max(1.6, 0.011·√n)` at z5, `max(3, 0.03·√n)` at z9, `max(6, 0.06·√n)` at z13; fixed colour stops share `[0.05, 0.12, 0.2, 0.3, 0.45]`, mean `[1, 2.5, 4, 6, 9]`, cancelled `[0.01, 0.03, 0.05, 0.08, 0.15]` on `DELAY_SCALE`; `None` → `#c3c9d0` with tooltip "zu wenige Daten"; labels for large stations from zoom 6.3; all stations from zoom 8 in "Große" mode; play steps 700 ms; density weight `√n` or `√nd`.
- Offline: if `window.maplibregl` is missing, the stage shows "Karte nicht verfügbar (keine Internetverbindung)"; if the style fails to load, the map switches to a background-only style (`#eef0f2`) and shows "Hintergrundkarte nicht erreichbar" while stations still draw.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_mapdata.py
from mapdata import card_data

def test_card_data():
    pts, h = station_points(ST, MT), station_hours(ST, MT.assign(hour=8))
    c = card_data("8000001", pts, h)
    assert c["name"] == "Hbf" and c["n_stops"] == 100 and len(c["bars"]) == 24 and c["bars"][8] == 0.2
    assert card_data("nope", pts, h) is None
```

```python
# tests/test_app.py: extend test_app_serves_index
    assert 'id="map"' in r.text and "map-stations" in r.text  # map.js inlined: ui.include_js(..., method="inline")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_mapdata.py tests/test_app.py -v`
Expected: FAIL (`ImportError: card_data`, missing `id="map"`).

- [ ] **Step 3: Implement `card_data`, `map.js`, the Karte panel and its CSS**

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Check the map with the Playwright browser tool (1440×900; the built-in pane has no WebGL)**

Expected, with screenshots kept under `.superpowers/brainstorm/shots/` (gitignored):
1. Germany with ~107 large stations; zoom to 9 near Köln shows all stations and the grey tracks.
2. Clicking Köln Hbf fills the card; "Ganzes Profil öffnen" switches to Bahnhöfe & Linien.
3. "Nach Stunde" at 17:00 changes colours; with one month selected in the filter, the note "Stundenwerte: ganzes Jahr" is visible; ▶ runs through the day.
4. Selecting only Fernverkehr redraws the stations without moving the view.
5. No category selected: stations disappear, KPIs show "–", no traceback in the app log.
6. With `**/tiles.openfreemap.org/**` blocked (Playwright route): "Hintergrundkarte nicht erreichbar" and stations still visible.

- [ ] **Step 6: Commit**

```bash
git add app/ tests/test_mapdata.py tests/test_app.py
git commit -m "feat(app): MapLibre map component and Karte tab"
```

### Task 11: GitHub Pages workflow and public repository

**Files:**
- Create: `.github/workflows/pages.yml`
- Modify: `README.md` (section "Online-Version")

**Interfaces:**
- Consumes: `app/` (Tasks 9–10), `data/processed/` (Task 8).
- Produces: a Pages deployment at `https://t-groessl.github.io/<repo>/` built by `uvx shinylive@0.8.13 export app site` and `mkdir -p site/data && cp data/processed/*.parquet data/processed/manifest.json site/data/`, with `actions/checkout@v4`, `astral-sh/setup-uv@v6`, `actions/upload-pages-artifact@v3` (path `site`), deploy job `actions/deploy-pages@v4` (environment `github-pages`), permissions `contents: read`, `pages: write`, `id-token: write`, concurrency group `pages`, triggers `push` on `main` and `workflow_dispatch`.

- [ ] **Step 1: Export locally and check the browser build**

Run: `uv run shinylive export app site && mkdir -p site/data && cp data/processed/* site/data/` then add a launch entry `{"name":"site","runtimeExecutable":"uv","runtimeArgs":["run","python","-m","http.server","8080","-d","site"],"port":8080}` and open it with `preview_start` (app shell) and the Playwright browser tool (map; the built-in pane has no WebGL). Add `site/` to `.gitignore`.
Expected: the app loads (first load up to ~60 s), the filters appear after "Lade Daten …", KPIs and the map show the same numbers as the local run, MapLibre loads as ruled in Task 7. Any `ModuleNotFoundError` here means an import outside the allowed runtime set.

- [ ] **Step 2: Write `.github/workflows/pages.yml` and the README section**

README gets: the link placeholder, what the online version is (same code, runs in the browser, first load slow), and that the local run stays the primary way.

- [ ] **Step 3: Create the public repository (Tobias) and enable Pages**

Before the repository goes public:
- Check that no tracked file contains the `.env` values. Compare in a script and print only file names, never the values.
- Decided 2026-11-19: `notes.md`, `docs/CSTAT_Project.pdf`/`.pptx` and `docs/api-specs/` stay private. They are in `.gitignore` and were never committed; check with `git ls-files` that none of them is tracked.

Then ask Tobias to run, from `/media/win/Projects/CSTAT`:

```bash
gh repo create zugverspaetung-eda --public --source . --push
```

Then run: `gh api --method POST repos/t-groessl/zugverspaetung-eda/pages -f build_type=workflow` and, if the push happened before Pages was enabled, `gh workflow run pages.yml`.

- [ ] **Step 4: Verify the deployment**

Run: `gh run watch --exit-status` (pick the latest run id from `gh run list`), then open `https://t-groessl.github.io/zugverspaetung-eda/` with the Playwright browser tool.
Expected: workflow green (build ≈ 1 min with the bundle, deploy ≈ 20 s), app loads, the MapLibre map renders with tiles, no console errors about `/data/` fetches.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/pages.yml README.md .gitignore
git commit -m "ci: deploy Shinylive export to GitHub Pages"
git push
```

### Task 12: Zeitmuster tab

**Files:**
- Modify: `app/app.py` (replace the Zeitmuster placeholder), `app/charts.py`
- Test: `tests/test_charts.py`

**Interfaces:**
- Consumes: `agg_hour_weekday_type`, `agg_daily_type`, `agg_station_month_type`, `stops_sample` via `tables()`, filtered with `filter_frame` and `ratios`.
- Produces in `app/charts.py`: `heatmap_hour_weekday(df: pd.DataFrame, value: str = "share_delayed") -> go.Figure` (df from `ratios(..., ["hour", "weekday"])`, y labelled with `WEEKDAY_LABELS`, `DELAY_SCALE`), `line_by_month(df: pd.DataFrame, value: str) -> go.Figure` (one line per `train_category`, `CATEGORY_COLORS`), `delay_histogram(delays: pd.Series, log_y: bool) -> go.Figure` (1-minute bins from −5 to 120, values above 120 collected in the last bin, vertical line at `DELAY_THRESHOLD` with annotation "verspätet ab 6 min"), `boxplot_by_category(df: pd.DataFrame) -> go.Figure` (x `train_category`, y `arr_delay`, y-range capped at 60 with a note that outliers are cut), `daily_line(df: pd.DataFrame) -> go.Figure` (x `date`, one line per category, dates with `is_holiday_national` true as markers on the x-axis).
- App inputs on this tab: `ui.input_radio_buttons("time_value", "Kennzahl", {"share_delayed": "Anteil verspätet", "mean_delay": "Ø Verspätung (min)"})`, `ui.input_switch("hist_log", "Logarithmische y-Achse", True)`.

- [ ] **Step 1: Write the failing chart tests**

```python
def test_heatmap_and_lines(tiny_ratios):  # fixture: see below
    from charts import daily_line, delay_histogram, heatmap_hour_weekday, line_by_month, boxplot_by_category
    assert heatmap_hour_weekday(tiny_ratios).data[0].type == "heatmap"
    assert len(line_by_month(tiny_ratios, "share_delayed").data) == tiny_ratios.train_category.nunique()
    assert delay_histogram(pd.Series([0, 1, 7, 200]), log_y=True).layout.yaxis.type == "log"
    assert boxplot_by_category(pd.DataFrame({"train_category": ["S-Bahn"], "arr_delay": [3]})).data[0].type == "box"
    assert daily_line(tiny_ratios).layout.xaxis.title.text == "Datum"
```

Add the `tiny_ratios` fixture to `tests/conftest.py`: 8 rows with 8 distinct (`hour`, `weekday`) pairs, 2 `train_category` values, 2 `month` values, 2 `date` values of which one has `is_holiday_national` true, the five measure columns and `mean_delay`, `share_delayed`, `share_canceled`. The heatmap uses only `hour`, `weekday` and the value column; the line charts group by category themselves.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_charts.py -v`
Expected: FAIL with `ImportError` on the new chart names.

- [ ] **Step 3: Implement the five chart builders and the Zeitmuster tab layout**

Layout: `ui.layout_columns(col_widths=[7, 5])` heatmap + month line; below, histogram + boxplots; below, the daily line full width. Each render wraps its frame with `figure_or_placeholder`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all pass.

- [ ] **Step 5: Check in the built-in browser**

Expected: heatmap shows the evening peak (16–19 h) on weekdays; histogram has a visible spike at 0 and the 6-min line; the daily line marks 2025-12-25 and 2026-10-03.

- [ ] **Step 6: Commit**

```bash
git add app/app.py app/charts.py tests/test_charts.py tests/conftest.py
git commit -m "feat(app): Zeitmuster tab"
```

### Task 13: Bahnhöfe & Linien tab

**Files:**
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_charts.py`

**Interfaces:**
- Consumes: `agg_station_kpi`, `agg_station_month_type`, `agg_station_hour_type` (summed over the selected categories), `agg_major_hour_weekday_type`, `agg_line_route`, `agg_line_kpi`, `stations` (with `station_id`, Task 8), `profile_station` (Task 10).
- Stations are physical stations: the picker, the ranking and every station profile aggregate all EVAs of one `station_id` (measures are additive); the picker is `ui.input_selectize("station", "Bahnhof", choices)` with `{station_id: name}` (name and order from `physical_stations`, large stations first, then `n_stops`). When `profile_station()` changes, `ui.update_selectize("station", selected=profile_station())`.
- Produces in `app/charts.py`: `station_profile(df: pd.DataFrame) -> go.Figure` (x hour 0–23, bars `n_valid` on a secondary axis, line `share_delayed`), `station_heatmap(df: pd.DataFrame) -> go.Figure` (hour × weekday for one major station, reuse `heatmap_hour_weekday`), `station_mix(df: pd.DataFrame) -> go.Figure` (horizontal bars: `n_stops` and `share_delayed` per `train_category` for one station, from `ratios(agg_station_month_type[eva], ["train_category"])`), `route_profile(df: pd.DataFrame) -> go.Figure` (x `route_pos`, y `mean_delay` with `p50_delay`/`p90_delay` band, hover `station_name` and `n_valid`; input = `add_ratios(agg_line_route[line_key])`), `parcoords(df: pd.DataFrame) -> go.Figure` (`go.Parcoords` over `n_stops`, `mean_delay`, `p50_delay`, `p90_delay`, `share_delayed`, `share_canceled`, `delay_gain`, coloured by `share_delayed`; input = `add_ratios(agg_line_kpi)`).
- App: ranking `render.data_frame` returning `render.DataGrid(df, filters=True, height="420px")` over `ratios(filtered agg_station_month_type, ["eva"])` merged with `agg_station_kpi` columns `name`, `p50_delay`, `p90_delay`, restricted by `ui.input_numeric("min_stops", "Mindestanzahl Halte", 5000)`; station picker `@render.ui` → `ui.input_selectize("station", "Bahnhof", choices)` with choices `{eva: name}` sorted major first then by `n_stops`; line picker `ui.input_selectize("line", "Linie", choices)` from `agg_line_kpi` filtered by the selected categories, sorted by `n_stops`; parcoords over `agg_line_kpi` for the selected categories with `ui.input_slider("parcoords_top", "Linien (nach Halten)", 20, 300, 100)`.

- [ ] **Step 1: Write the failing chart tests**

```python
def test_station_and_line_charts():
    from charts import parcoords, route_profile, station_mix, station_profile
    prof = pd.DataFrame({"hour": range(24), "n_valid": [10] * 24, "share_delayed": [0.1] * 24, "mean_delay": [2.0] * 24})
    assert len(station_profile(prof).data) == 2
    mix = pd.DataFrame({"train_category": ["S-Bahn", "Fernverkehr"], "n_stops": [100, 10], "share_delayed": [0.1, 0.4]})
    assert station_mix(mix).data[0].orientation == "h"
    route = pd.DataFrame({"route_pos": [2, 3], "station_name": ["A", "B"], "n_valid": [5, 5], "mean_delay": [1.0, 2.0], "p50_delay": [1, 2], "p90_delay": [3, 4]})
    assert route_profile(route).layout.xaxis.title.text == "Position im Laufweg"
    kpi = pd.DataFrame({"line_key": ["RE 1 -> X"], "n_stops": [10], "mean_delay": [2.0], "p50_delay": [1.0], "p90_delay": [5.0], "share_delayed": [0.2], "share_canceled": [0.01], "delay_gain": [1.5]})
    assert parcoords(kpi).data[0].type == "parcoords"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_charts.py -v`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement the chart builders and the tab**

Layout: top row ranking grid (left, 7) and station profile plus train mix (right, 5; heatmap below them when the station is major, else a note "Stundenprofil über alle Wochentage"); second row line picker + route profile; third row parcoords full width with one explanatory sentence ("Jede Linie ist eine Linie; Achsen ziehen filtert").

- [ ] **Step 4: Run tests and check in the browser**

Run: `uv run pytest -v` → all pass. Browser: pick "Berlin Ostkreuz" (must have a profile, from the `additionalIds` match); on the Karte tab click Köln Hbf → "Ganzes Profil öffnen" lands here with Köln Hbf selected; pick an ICE line and see delay grow along the route, brush an axis in the parcoords.

- [ ] **Step 5: Commit**

```bash
git add app/app.py app/charts.py tests/test_charts.py
git commit -m "feat(app): Bahnhöfe & Linien tab with route propagation and parallel coordinates"
```

### Task 14: Zusammenhänge tab (Cramér's V, η², IV/WoE, mosaic, scatter)

**Files:**
- Create: `app/stats.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_stats.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: `stops_sample` filtered by months/categories, valid rows only (`delayed` not NULL).
- Produces in `app/stats.py`: `hour_band(hour: pd.Series) -> pd.Series` with ordered categories `"Nacht (0–5)"`, `"Morgen (6–9)"`, `"Tag (10–15)"`, `"Abend (16–19)"`, `"Spätabend (20–23)"`; `FACTORS: dict[str, str]` = `{"train_category": "Zugkategorie", "hour_band": "Tageszeit", "weekday": "Wochentag", "month": "Monat", "is_holiday": "Feiertag (im Bundesland)", "station_category": "Bahnhofskategorie", "is_major": "Großer Bahnhof (DB-Kategorie 1–2)", "prev_delayed": "Vorheriger Halt verspätet"}`; `prepare_factors(df: pd.DataFrame) -> pd.DataFrame` (adds `hour_band`, `prev_delayed` = `prev_dep_delay >= 6` as `"ja"/"nein"/"unbekannt"`, casts factor columns to string with missing values as `"unbekannt"`); `cramers_v(x: pd.Series, y: pd.Series) -> float` (chi² computed with numpy from `pd.crosstab`: `expected = outer(row sums, col sums) / n`, summed over cells with `expected > 0`; result `sqrt(chi2 / (n * (min(r, c) - 1)))`, `0.0` when either variable has fewer than two levels; no scipy); `correlation_ratio(groups: pd.Series, values: pd.Series) -> float` (η² = between-group sum of squares / total); `woe_iv(factor: pd.Series, target: pd.Series) -> tuple[pd.DataFrame, float]` (columns `level`, `n`, `n_delayed`, `share_delayed`, `woe`, `iv`; 0.5 Laplace smoothing on both counts; event = delayed); `association_table(df: pd.DataFrame) -> pd.DataFrame` (one row per FACTORS key: `factor`, `label`, `cramers_v`, `eta2` against `arr_delay`, `iv`, sorted by `cramers_v` desc); `contingency(df: pd.DataFrame, factor: str) -> pd.DataFrame` (crosstab factor × delayed with counts).
- Produces in `app/charts.py`: `association_bars(df: pd.DataFrame, metric: str) -> go.Figure`, `woe_bars(df: pd.DataFrame) -> go.Figure` (WoE per level, colour by sign, hover `n`, `share_delayed`), `mosaic(ct: pd.DataFrame, x_label: str) -> go.Figure` (variable-width stacked bars: bar width ∝ row total, segments = delayed share, built with `go.Bar` and explicit `x`/`width`), `scatter_prev_delay(df: pd.DataFrame) -> go.Figure` (≤ 20,000 points sampled with `random_state=0`, `prev_dep_delay` vs `arr_delay`, opacity 0.2, plus the binned mean line for 1-minute bins 0–60).
- App inputs: `ui.input_select("factor", "Faktor", FACTORS)` driving WoE bars and mosaic.

- [ ] **Step 1: Write the failing stats tests**

```python
# tests/test_stats.py
import numpy as np
import pandas as pd
import pytest
from stats import association_table, contingency, correlation_ratio, cramers_v, hour_band, prepare_factors, woe_iv

def test_cramers_v_extremes():
    x = pd.Series(["a"] * 50 + ["b"] * 50)
    assert cramers_v(x, x) == pytest.approx(1.0, abs=1e-6)
    y = pd.Series(["u", "v"] * 50)
    assert cramers_v(x, y) == pytest.approx(0.0, abs=1e-6)

def test_correlation_ratio_extremes():
    g = pd.Series(["a"] * 10 + ["b"] * 10)
    assert correlation_ratio(g, pd.Series([1.0] * 10 + [5.0] * 10)) == pytest.approx(1.0)
    assert correlation_ratio(g, pd.Series([1.0, 5.0] * 10)) == pytest.approx(0.0)

def test_woe_iv_direction():
    factor = pd.Series(["x"] * 100 + ["y"] * 100)
    target = pd.Series([True] * 80 + [False] * 20 + [True] * 20 + [False] * 80)
    table, iv = woe_iv(factor, target)
    assert table.set_index("level").loc["x", "woe"] > 0 > table.set_index("level").loc["y", "woe"]
    assert iv > 1.0

def test_hour_band_and_factors():
    assert hour_band(pd.Series([0, 6, 10, 16, 20])).astype(str).tolist() == ["Nacht (0–5)", "Morgen (6–9)", "Tag (10–15)", "Abend (16–19)", "Spätabend (20–23)"]
    df = pd.DataFrame({"hour": [8, 18], "weekday": [1, 6], "month": ["2026-01"] * 2, "is_holiday": [False, True], "station_category": [1, None], "is_major": [True, False], "train_category": ["S-Bahn", "Fernverkehr"], "prev_dep_delay": [10, None], "arr_delay": [7, 0], "delayed": [True, False]})
    f = prepare_factors(df)
    assert f.prev_delayed.tolist() == ["ja", "unbekannt"]
    t = association_table(f)
    assert list(t.columns) == ["factor", "label", "cramers_v", "eta2", "iv"] and len(t) == 8
    assert contingency(f, "train_category").shape == (2, 2)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_stats.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'stats'`.

- [ ] **Step 3: Implement `app/stats.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_stats.py -v`
Expected: 4 passed.

- [ ] **Step 5: Add chart tests, implement the four chart builders and the tab**

Test (append to `tests/test_charts.py`): `mosaic(ct, "Zugkategorie")` returns a figure whose bar widths sum to 1 (± 1e-6) and whose segment count equals rows × 2; `scatter_prev_delay` on 30,000 synthetic rows returns ≤ 20,000 points in trace 0 and a second line trace. Layout: association bars with `ui.input_radio_buttons("assoc_metric", ..., {"cramers_v": "Cramér's V", "eta2": "η² (Korrelationsverhältnis)", "iv": "Information Value"})` on the left, factor picker + WoE bars right; below mosaic + scatter; a `ui.markdown` box with one sentence per measure (what it measures, its range).

- [ ] **Step 6: Run tests and check in the browser**

Run: `uv run pytest -v` → all pass. Browser: `prev_delayed` and `train_category` should top the Cramér's V ranking; the mosaic for Zugkategorie shows Fernverkehr with the largest delayed share and the narrowest bar.

- [ ] **Step 7: Commit**

```bash
git add app/stats.py app/app.py app/charts.py tests/test_stats.py tests/test_charts.py
git commit -m "feat(app): Zusammenhänge tab with Cramér's V, eta squared, IV/WoE, mosaic and scatter"
```

### Task 15: Cluster tab

**Files:**
- Create: `app/cluster.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_cluster.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: `agg_station_hour_type` (summed over categories per `eva` and `hour`), `stations`, `agg_station_kpi`.
- Produces in `app/cluster.py`: `profile_matrix(hour_table: pd.DataFrame, min_stops: int = 5000, mode: str = "absolut") -> pd.DataFrame` (index `eva`, columns 0–23 = `share_delayed` per hour; stations with `n_valid` sum ≥ `min_stops`; missing hours filled with the station's mean; `mode="relativ"` subtracts the row mean); `cluster_stations(profiles: pd.DataFrame, k: int, method: str = "kmeans") -> pd.Series` (labels 0..k−1 indexed by `eva`; `KMeans(n_clusters=k, n_init=10, random_state=0)` or `AgglomerativeClustering(n_clusters=k, linkage="ward")`); `pca_2d(profiles: pd.DataFrame) -> tuple[pd.DataFrame, list[float]]` (columns `pc1`, `pc2`, explained variance ratios); `cluster_summary(profiles, labels, stations_kpi) -> pd.DataFrame` (cluster, n_stations, mean share_delayed, three example station names with the most stops).
- Produces in `app/charts.py`: `pca_scatter(df: pd.DataFrame) -> go.Figure` (`pc1`, `pc2`, colour `cluster` as string, hover `name`), `cluster_profiles(profiles: pd.DataFrame, labels: pd.Series) -> go.Figure` (mean profile per cluster, x hour), `cluster_map(df: pd.DataFrame) -> go.Figure` (`px.scatter_mapbox` with `mapbox_style="carto-positron"`, discrete colour by `cluster` as string, size `n_stops` with `size_max=14`, zoom 5, center lat 51.1 lon 10.4, hover `name`; the only plotly map left in the app).
- App inputs: `ui.input_slider("k", "Anzahl Cluster", 2, 8, 4)`, `ui.input_radio_buttons("method", "Verfahren", {"kmeans": "k-Means", "ward": "Hierarchisch (Ward)"})`, `ui.input_radio_buttons("profile_mode", "Profil", {"absolut": "absolut", "relativ": "relativ zum Bahnhofsmittel"})`, `ui.input_numeric("cluster_min_stops", "Mindestanzahl gültiger Halte", 5000)`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_cluster.py
import numpy as np
import pandas as pd
from cluster import cluster_stations, pca_2d, profile_matrix

def synthetic_hours():
    rows = []
    for eva, base in [("08000001", 0.1), ("08000002", 0.1), ("08000003", 0.4), ("08000004", 0.4)]:
        for h in range(24):
            if eva == "08000002" and h == 3:
                continue  # missing hour
            n = 300
            rows.append({"eva": eva, "hour": h, "n_stops": n, "n_valid": n, "sum_delay": 0, "n_delayed": int(n * base), "n_canceled": 0})
    return pd.DataFrame(rows)

def test_profile_matrix_fills_missing_hour_and_filters():
    p = profile_matrix(synthetic_hours(), min_stops=1000)
    assert p.shape == (4, 24) and not p.isna().any().any()
    assert profile_matrix(synthetic_hours(), min_stops=100000).empty
    assert np.allclose(profile_matrix(synthetic_hours(), min_stops=1000, mode="relativ").mean(axis=1), 0)

def test_clusters_and_pca():
    p = profile_matrix(synthetic_hours(), min_stops=1000)
    labels = cluster_stations(p, k=2)
    assert labels.loc["08000001"] == labels.loc["08000002"] != labels.loc["08000003"]
    assert cluster_stations(p, k=2, method="ward").nunique() == 2
    coords, ratios = pca_2d(p)
    assert list(coords.columns) == ["pc1", "pc2"] and len(ratios) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cluster.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'cluster'`.

- [ ] **Step 3: Implement `app/cluster.py`, the three chart builders (with a one-line test each in `tests/test_charts.py`) and the tab**

Layout: controls in a left card (3), PCA scatter (5) with the explained variance in the title, cluster profiles (4); below, the map and the `cluster_summary` table (`render.data_frame`). Clustering runs in a `@reactive.calc` so all three outputs share one result.

- [ ] **Step 4: Run tests and check in the browser**

Run: `uv run pytest -v` → all pass. Browser: k = 4 absolute profiles separate "always punctual" small stations from big hubs; `relativ` mode separates morning-peak from evening-peak stations; the map colours follow the clusters; changing k re-renders within a second.

- [ ] **Step 5: Commit**

```bash
git add app/cluster.py app/app.py app/charts.py tests/test_cluster.py tests/test_charts.py
git commit -m "feat(app): Cluster tab with k-means, Ward and PCA"
```

### Task 16: Datenqualität and Über tabs

**Files:**
- Modify: `app/app.py`, `app/charts.py`, `README.md`
- Test: `tests/test_charts.py`

**Interfaces:**
- Consumes: `data_quality`, `dq_daily`, `collector_runs`, `stations`, `manifest`.
- Produces in `app/charts.py`: `dq_bars(df: pd.DataFrame, value: str, title: str) -> go.Figure` (x `month`, bars; used for `n_planless_hours`, the share columns and `missing_hours` = `hours_expected − hours_with_data`); `label_source_bars(df: pd.DataFrame) -> go.Figure` (per month, stacked shares of reported / stale forecast / plan copy among `n_arr_labels`); `collector_gaps(df: pd.DataFrame) -> go.Figure` (scatter of `gap_h` over `run_start`, points over 7 h highlighted, dashed line at 6 h); `bad_labels_daily(df: pd.DataFrame) -> go.Figure` (daily share of plan copies and stale forecasts).
- Datenqualität tab, opening with the label story (it explains why some days look too punctual): `label_source_bars`, `collector_gaps` and `bad_labels_daily` with a short German reading under each (collector every ~6 h, feed keeps a stop ~6–7 h, longer gaps produce stale forecasts and copied plan times that read as 0; worse from July 2026; worst day 2026-08-28), and a card with the five worst days from `dq_daily`. Then `render.data_frame` of `data_quality` with derived columns `missing_hours`, `share_canceled`, `share_replacement`, `share_no_plan`, `share_no_arrival` (formatted); three `dq_bars` (Stunden ohne Fahrplandaten = `n_planless_hours`, Ausfallquote, Anteil ohne Planeintrag); a card "Bahnhöfe ohne Koordinaten" with `unmatched_stations` count and stop share from `manifest` and a list of the five largest unmatched stations from `stations`; a `ui.markdown` list of limitations in German (copied plan times and stale forecasts are excluded from delay figures, because in the raw data they make bad-gap days look too punctual; Bus/SEV has no reliable real-time data; rows without train type are dropped; missing hours per the dataset notes; `hours_expected` is days × 24 on naive local timestamps, so the DST switch makes March show one hour short and October one hour doubled; cancelled stops carry no delay; no delay causes; departure vs arrival delay; origin stops without arrival; holidays by federal state of the station, nationwide only where the station is unmatched; sample vs aggregates).
- Über tab: `ui.markdown` with purpose, data source and licence lines (Deutsche Bahn via piebro/deutsche-bahn-data, CC BY 4.0; station coordinates db-stations 5.0.2, CC BY 4.0; background map OpenFreeMap, © OpenMapTiles, data © OpenStreetMap contributors (ODbL); map library MapLibre GL JS, BSD-3-Clause), method glossary (Cramér's V, η², IV/WoE, Mosaikplot, Parallelkoordinaten, k-Means, Ward, PCA: one sentence each), definitions (verspätet ≥ 6 min, Ankunftsverspätung, Ausfall), period from `manifest`, link to the repository and the hosted version, author and module line.

- [ ] **Step 1: Write the failing chart test**

```python
def test_label_charts():
    from charts import collector_gaps, label_source_bars
    dq = pd.DataFrame({"month": ["2026-10"], "n_arr_labels": [100], "n_plan_copy": [4], "n_stale": [4]})
    assert len(label_source_bars(dq).data) == 3
    runs = pd.DataFrame({"run_start": pd.to_datetime(["2026-10-01 00:00", "2026-10-01 06:00"]), "gap_h": [6.0, 11.7]})
    assert collector_gaps(runs).data

def test_dq_bars():
    from charts import dq_bars
    df = pd.DataFrame({"month": ["2026-01"], "hours_with_data": [700], "hours_expected": [744]})
    fig = dq_bars(df.assign(missing_hours=df.hours_expected - df.hours_with_data), "missing_hours", "Fehlende Stunden")
    assert fig.data[0].y[0] == 44
```

- [ ] **Step 2: Run test to verify it fails, implement, run again**

Run: `uv run pytest tests/test_charts.py -v` → FAIL on import → implement → PASS.

- [ ] **Step 3: Check in the browser and update the README status line**

Expected: July 2026 shows the largest bar for hours without plan data (102); October 2026 the lowest reported share (91.9 %); unmatched stations card shows 27 stations / 0.4 % (values from the manifest). README "Status" becomes a feature list with the tab names.

- [ ] **Step 4: Commit**

```bash
git add app/app.py app/charts.py tests/test_charts.py README.md
git commit -m "feat(app): Datenqualität and Über tabs"
```

### Task 17: Stretch layer (where delay builds up)

**Files:**
- Modify: `etl/aggregate.py`, `etl/build.py`, `app/loader.py`, `app/mapdata.py`, `app/www/map.js`, `app/app.py`
- Test: `tests/test_aggregate.py`, `tests/test_mapdata.py`
- Rebuild: `data/processed/`

**Interfaces:**
- Produces in `etl/aggregate.py`: `agg_stretch(con) -> pd.DataFrame` with columns `eva_a`, `eva_b` (`eva_a < eva_b` as strings), `train_category`, `month`, `n_runs`, `n_gain`, `sum_gain` (all counts `::bigint`). Pairs come from the `stops` view restricted to `route_pos < 100`: per `ride_key` ordered by `route_pos`, `lag(eva)` and `lag(route_pos)`; keep rows with `prev_pos = route_pos - 1` and `prev_eva <> eva`; gain = `arr_delay - prev_dep_delay` (NULL if either is NULL).
- `assemble_tables` and `TABLES` gain `agg_stretch`.
- Produces in `app/mapdata.py`: `MIN_GAIN = 30`; `stretch_payload(stations: pd.DataFrame, stretch: pd.DataFrame) -> dict` with lists `a_lon`, `a_lat`, `b_lon`, `b_lat`, `n` (n_runs), `gain` (`sum_gain / n_gain`). Stretches are pooled per unordered `station_id` pair (input already filtered by months and categories); pairs inside one station and pairs without coordinates are dropped, then pooled pairs with `n_gain < MIN_GAIN` (`sum_gain` = `coalesce(sum, 0)` in the ETL).
- JavaScript: `Shiny.addCustomMessageHandler("map-stretches", payload)`; line layer below the stations: colour from `GAIN_SCALE` at gain stops `[-1.5, -0.3, 0, 1.2, 3]`, width `max(0.6, 0.006·√n)` at z5 → `max(1.5, 0.03·√n)` at z10, opacity 0.95 at z9 → 0.35 at z12; the Strecken checkbox becomes active, and its legend reads "holt auf · ±0 · +3 min".

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_aggregate.py
def test_stretch_gain_from_reported_values(con):
    df = ag.agg_stretch(con).set_index(["eva_a", "eva_b"])
    assert len(df) == 2  # additional stop 101 and single-stop rides never form a stretch
    a = df.loc[("08000284", "08089028")]
    assert a.n_runs == 2 and a.n_gain == 1 and a.sum_gain == 7  # day 1: arr 10 at pos 2 − dep 3 at pos 1; day 2 plan copy
    b = df.loc[("08000284", "08099999")]
    assert b.n_runs == 2 and b.n_gain == 0 and b.sum_gain == 0  # cancelled and stale forecast carry no delay
    assert set(df.train_category) == {"Regionalverkehr"} and set(df.month) == {"2026-01"}
```

```python
# tests/test_mapdata.py
from mapdata import MIN_GAIN, stretch_payload

def test_stretch_payload_pools_and_filters():
    s = pd.DataFrame({"eva_a": ["08000001", "08000002", "08000001", "08000002"],
                      "eva_b": ["08000003", "08000003", "08000002", "08099999"],
                      "train_category": "Regionalverkehr", "month": "2026-01",
                      "n_runs": [40, 20, 50, 50], "n_gain": [20, 20, 50, 50], "sum_gain": [20, 60, 0, 0]})
    pl = stretch_payload(ST, s)
    assert pl["n"] == [60] and pl["gain"] == [2.0]  # two EVA pairs of one station pair pooled; same-station and unplaceable dropped
    assert stretch_payload(ST, s.assign(n_gain=10))["n"] == []  # pooled n_gain 20 < MIN_GAIN
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_aggregate.py tests/test_mapdata.py -v`
Expected: FAIL with `AttributeError: ... agg_stretch` and `ImportError: stretch_payload`.

- [ ] **Step 3: Implement `agg_stretch`, `stretch_payload`, the `map-stretches` layer and the effect that sends it**

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Rebuild the bundle (aggregates only)**

Run the Task 8 Step 5 command again.
Expected: `agg_stretch` about 145 k rows and 1.5–2 MB (2026-03 alone: 11,892 rows, 8,272 pairs); size check passes; total ≈ 22 MB.

- [ ] **Step 6: Check in the Playwright browser**

Expected: Strecken on → lines between neighbouring stations, mostly orange, blue where trains make up time; only Fernverkehr → long nonstop ICE stretches remain; at zoom 11 lines fade and the tracks show through; turning the layer off hides the legend.

- [ ] **Step 7: Commit**

```bash
git add etl/ app/ tests/ data/processed/
git commit -m "feat: stretch table and map layer for where delay builds up"
```

### Task 18: Polish, install test, deploy check

**Files:**
- Modify: `app/app.py`, `app/www/style.css`, `README.md`, `requirements.txt`

- [ ] **Step 1: Consistency pass**

Every figure goes through `base_layout`; every tab has a one-sentence German intro (`ui.p`) saying what the view answers; the filter control states the active period and the 6-minute definition; tab order and titles exactly: Karte, Zeitmuster, Bahnhöfe & Linien, Zusammenhänge, Cluster, Datenqualität, Über. Remove the "Folgt." placeholders.

- [ ] **Step 2: Clean-environment install test on a second interpreter**

```bash
uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt
uv venv --seed --python 3.13 .venv-test && .venv-test/bin/python -m pip install -r requirements.txt && .venv-test/bin/python -m shiny run app/app.py --port 8001
```

Expected: install succeeds without compiling anything, app serves on 8001 and loads the bundle (check one tab in the browser pane via a second launch entry or `curl -s localhost:8001 | grep -c explorieren`). Remove `.venv-test` afterwards and add it to `.gitignore`.

- [ ] **Step 3: Shinylive deploy check**

Push, wait for the Pages workflow (`gh run watch --exit-status`), open the public URL in the built-in browser, walk through all seven tabs (Playwright browser tool for the map).
Expected: all tabs render; note the cold-load time in the README (open the link before the pitch).

- [ ] **Step 4: Full test run and commit**

Run: `uv run pytest -v` → all pass.

```bash
git add -A
git commit -m "chore: polish, install test on Python 3.13, README"
git push
```

### Task 19 (optional, only after Task 18): Vorhersage tab

**Files:**
- Create: `app/model.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_model.py`

**Interfaces:**
- Consumes: `stops_sample` (valid rows), `prepare_factors` (Task 14).
- Produces: `fit_model(df: pd.DataFrame) -> tuple[Pipeline, dict[str, float]]` (`ColumnTransformer` one-hot on `train_category`, `hour_band`, `weekday`, `is_holiday`, `is_major`, `station_category` + numeric `prev_dep_delay` clipped to 0–60 with missing → 0 plus indicator; `LogisticRegression(max_iter=500, class_weight="balanced")`; 80/20 split `random_state=0`; metrics `auc`, `accuracy`, `n_train`); `coefficients(pipe: Pipeline) -> pd.DataFrame` (`feature`, `coef`, sorted by abs); `predict_one(pipe: Pipeline, **features) -> float` (probability delayed).
- Produces in `app/charts.py`: `coef_bars(df: pd.DataFrame, top: int = 20) -> go.Figure`.
- App: fit once in a `@reactive.calc` on the filtered sample; what-if form (category, Tageszeit, Wochentag, Feiertag, großer Bahnhof, Bahnhofskategorie, Verspätung am vorherigen Halt) with a `ui.value_box` showing the probability; AUC shown in the card header; one sentence that this is a descriptive, explainable model, not a forecast product.

- [ ] **Step 1: Write the failing tests** (`test_fit_model_returns_auc_above_chance` on 2,000 synthetic rows where `prev_dep_delay` drives `delayed`; `test_predict_one_moves_with_prev_delay`: probability at `prev_dep_delay=30` > at 0).
- [ ] **Step 2: Run to verify failure, implement `app/model.py`, the chart and the tab, run to pass.**
- [ ] **Step 3: Verify in both run modes (local and Shinylive export), commit `feat(app): optional Vorhersage tab`.**

### Task 20: Pitch outline

**Files:**
- Create: `docs/pitch.md`

- [ ] **Step 1: Write `docs/pitch.md`** (German): 7-minute storyline with timings (Problem 0:30, Daten und Definition 1:00, Karten-Demo 1:00 (große Bahnhöfe, Stunden-Regler ▶, Strecken, Klick auf einen Bahnhof), Zeitmuster 1:00, Bahnhöfe & Linien 1:00, Zusammenhänge + Cluster 1:30, Datenqualität + Fazit 1:00), the exact click path per tab, three "Aha" numbers taken from the real bundle (fill in from the app), backup plan (open the Pages link before the talk, local run as fallback, screenshots folder `docs/screenshots/`), and the mapping from each course technique to the tab that shows it.
- [ ] **Step 2: Commit** `docs: pitch outline`.

---

## Self-review notes (2026-11-04)

- Spec coverage: §4 tables → Bundle schema (names refined; `agg_station_weekday` folded into `agg_major_hour_weekday_type`/`agg_hour_weekday_type`; `agg_line_kpi` added for the parallel coordinates); §6 tabs 1–8 → Tasks 7, 9, 10, 11, 12, 13, 15; §7 stack → Global Constraints; §8 M1 = Tasks 1–5, M2 = 6–9, M3 = 10–11, M4 = 12–13, M5 = 14, M6 = 16, M7 = 15; §12 risks → size check (Task 5), unmatched stations (Tasks 3, 13), install test on 3.13 (Task 14).
- Refinements over the spec, from the data checks: delay metric is the computed arrival delay, not `delay_in_min`; train categories are four with Regionalverkehr as the default; line keys carry the destination; station source is db-stations `full.ndjson` with `additionalIds`. Holidays follow spec §7 (state-level via the station's federal state) with a nationwide flag for the daily chart.
- Type consistency checked: `eva` string everywhere; measure column names identical in ETL (`MEASURES_SQL`), `ratios`, `kpis` and the chart inputs; `CATEGORIES` defined once in `etl.transform` and mirrored verbatim in `app.loader` (the app must not import `etl`).

## Self-review notes (revision 2, 2026-11-19)

- Source of the changes: notebooks 02 and 03 (executed outputs, cells named where used). Every new expected number in Tasks 2, 4, 5 and 13 is derived either from the fixture table in Task 1 or from those outputs.
- Fixture walk-through: snapshot times are UTC, January is UTC+1, so every snapshot marked "after" lies after the change time it covers in Berlin time; row 7's snapshot (08:30 Berlin) lies before its change time (08:45), which makes it a stale forecast; row 3 is the only cancelled stop of its 4-stop ride, so T3, not T2.
- Decisions taken here, open to Tobias's review: Bus/SEV stays a selectable category without delay figures (off by default); plan copies stay stops with an unknown delay rather than being deleted (notebook 03 §7); additional stops count as stops but not in route profiles.
- Not changed: Pyodide/Shinylive pins and the optional Vorhersage tab (Task 15). A tree model in the browser would need a newer Shinylive than the pinned one; decide that only if Task 15 starts.

## Self-review notes (revision 3, 2026-11-26)

- Spec coverage (amendment): §2 goals → Tasks 9–10 (map page, view persistence, slider, card, look), Task 17 (stretches); §5 data → Task 8 (station_id, is_major, hourly table), Task 17 (`agg_stretch`); §6 elements and values → Task 10 interfaces; §7 spike, offline behaviour, delivery, smoke checks → Tasks 7 and 10; §8 supersedes → Global Constraints, Bundle schema, Tasks 11–16 edits.
- Expected values come from the fixture walk-through (interim rows printed on 2026-11-26: R1 day 1 pos 2 arr 10 / prev dep 3, day 2 plan copy and stale forecast) and from measurements on the real data the same day (221 k hourly rows, 107 large stations, 5,368 physical stations, 2026-03 stretches 11,892 rows).
- Interface consistency: `station_points`/`station_hours`/`stations_payload`/`card_data` (Tasks 9–10) and `stretch_payload` (Task 17) share the `ST`/`MT` fixtures in `tests/test_mapdata.py`; `profile_station` is produced in Task 10 and consumed in Task 13; the filter inputs keep their v1.0 names `months` and `categories`.
