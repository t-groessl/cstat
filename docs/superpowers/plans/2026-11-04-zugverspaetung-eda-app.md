# Zugverspätungen explorieren – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Shiny-for-Python app (German UI) that explores one year of Deutsche Bahn stop-level delay data with the DSKIM1010 toolkit (distributions, Cramér's V, η², IV/WoE, mosaic plots, parallel coordinates, k-means/PCA), runs locally from a small committed data bundle and as a Shinylive export on GitHub Pages.

**Architecture:** Stage A (`etl/`) turns 12 raw monthly parquet files (2025-11 to 2026-10, ~180 M stops) into per-month interim files and then into a bundle of additive aggregate tables plus a 600 k-row stop sample in `data/processed/` (< 50 MB, committed). Stage B (`app/`) is one Shiny Express code base: `loader.py` reads the bundle from disk locally or via `pyfetch` in the browser; `stats.py`, `charts.py`, `cluster.py` hold the analysis and plotting; `app.py` holds only UI and render functions. Ratios are never stored, only counts and sums, so every tab can re-aggregate under the global month/category filters.

**Tech Stack:** Python 3.12 (floor 3.11), uv, Shiny for Python 1.9 (Express), shinywidgets 0.8, plotly 5.23, pandas 2.2.3, DuckDB 1.1.2, pyarrow 18.1.0, scikit-learn 1.6.1 (scipy via sklearn); dev only: huggingface-hub, holidays, shinylive 0.8.13, pytest, httpx. GitHub Actions + GitHub Pages for the hosted build.

**Spec:** `docs/superpowers/specs/2026-11-04-zugverspaetung-eda-app-design.md` (v1.0, approved 2026-11-04). Facts verified on the real October 2026 file on 2026-11-04 are recorded in "Data facts" below; where they refine the spec, this plan wins.

## Global Constraints

- Runtime dependencies of the app are exactly: shiny>=1.9,<2, shinywidgets>=0.8,<0.9, plotly==5.23.0, pandas==2.2.3, duckdb==1.1.2, pyarrow==18.1.0, scikit-learn==1.6.1 (pinned to Shinylive 0.10.16 / Pyodide 0.27.7). Nothing else is imported under `app/`. **No polars anywhere.**
- `requires-python = ">=3.11"`, `.python-version` = 3.12. After any dependency change: `uv lock && uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt`.
- Every file in `data/processed/` < 25 MiB, bundle total < 50 MB, plain git files (no LFS). `data/raw/` and `data/interim/` are gitignored.
- Delay definitions: `arr_delay` = minutes from `arrival_planned_time` to `arrival_change_time`, NULL when either is missing or the stop is cancelled; `delayed` = `arr_delay >= 6` (NULL when `arr_delay` is NULL); `canceled` = `arrival_is_canceled OR departure_is_canceled`. Cancelled and origin stops count in `n_stops`, never as delay 0. The raw `delay_in_min` is the **departure** delay and is not used as the delay metric.
- Keys: `eva` stays the raw 8-character string with leading zero (e.g. `08011160`) in every table; station names are labels, never keys. Train categories are exactly `Fernverkehr`, `Regionalverkehr`, `S-Bahn`, `Bus/SEV`; weekdays are ISO 1 (Mo) to 7 (So); months are strings `YYYY-MM`.
- Charts: plotly figures returned by functions in `app/charts.py`, rendered with `shinywidgets.render_widget`; maps use `px.scatter_mapbox(..., mapbox_style="open-street-map")` (no token; `scatter_map` does not exist in plotly 5.23). One palette (`CATEGORY_COLORS`, `DELAY_SCALE`) for the whole app. Load the `dataviz` skill before writing `app/charts.py`.
- Data path rules for the two run modes: local = `Path(__file__).resolve().parent.parent / "data" / "processed"`; browser (`sys.platform == "emscripten"`) = `pyodide.http.pyfetch(base + "/data/<table>.parquet")` with `base = href.split("/shinylive/")[0]` from `js.location.href`. Nothing large may live inside `app/` (everything there is bundled into `app.json`).
- UI text German, code, comments, commit messages and docs English. Attribution in the Über tab and README: data "Deutsche Bahn" via piebro/deutsche-bahn-data (CC BY 4.0); station coordinates db-stations 5.0.2 (DB Station&Service data, CC BY 4.0).
- Branch `main` (the Pages workflow triggers on it). Commit after every task, no attribution lines in commit messages. Tobias creates the public GitHub repository himself (Claude cannot create public surfaces).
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

## Bundle schema (single source of truth; `data/processed/<name>.parquet`, zstd)

Measure columns, identical meaning everywhere: `n_stops` (all stops), `n_valid` (stops with `arr_delay` not NULL), `sum_delay` (sum of `arr_delay` over valid stops), `n_delayed` (`delayed` true), `n_canceled` (`canceled` true). Ratios (`mean_delay = sum_delay / n_valid`, `share_delayed = n_delayed / n_valid`, `share_canceled = n_canceled / n_stops`) are computed in the app.

| Table | Grain / columns | Rows (est.) |
|---|---|---|
| `stops_sample` | 50,000 stops per month, deterministic (`order by hash(id)`): id, eva, station_name, train_type, train_category, line_key, route_pos, month, date, hour, weekday, is_holiday (state-level: holiday in the station's federal state, nationwide fallback for unmatched stations), arr_delay (Int16, nullable), dep_delay (Int16, nullable), delayed (bool, nullable), canceled, prev_dep_delay (Int16, nullable), is_major, station_category (Int8, nullable) | 600 k |
| `agg_station_month_type` | eva, month, train_category + measures | ~250 k |
| `agg_station_hour` | eva, hour + measures (all months, all categories) | ~127 k |
| `agg_major_hour_weekday_type` | eva (is_major only), hour, weekday, train_category + measures | ~67 k |
| `agg_hour_weekday_type` | month, hour, weekday, train_category + measures | ~8 k |
| `agg_daily_type` | date, month, weekday, is_holiday_national, train_category + measures | ~1.5 k |
| `agg_line_route` | line_key, train_category, route_pos, station_name (mode), n_stops, n_valid, sum_delay, n_delayed, p50_delay, p90_delay; lines with ≥ 6,000 stops in the period | ~80 k |
| `agg_line_kpi` | line_key, train_category, n_stops, n_valid, n_stations, sum_delay, n_delayed, n_canceled, p50_delay, p90_delay, delay_gain (mean arr_delay at last position minus at position 2) | ~3 k |
| `agg_station_kpi` | eva, name, is_major, category, n_stops, n_valid, sum_delay, n_delayed, n_canceled, p50_delay, p90_delay | ~5.3 k |
| `stations` | eva, name, lat, lon, category (Int8), federal_state, n_stops, is_major, matched | ~5.3 k |
| `data_quality` | month, n_stops, n_stations, hours_with_data, hours_expected, n_canceled, n_replacement, n_additional, n_no_plan, n_no_arrival, n_duplicate_ids | 12 |
| `manifest.json` | built_at, months (list), rows_raw, tables {name: {rows, bytes}}, unmatched_stations {count, stops} | – |

## Review Focus

1. Origin stops (no `arrival_planned_time`) must count in `n_stops` but never as delay 0 or as "pünktlich" → test in Task 2 (`test_origin_stop_has_null_delay`).
2. Cancelled stops carrying `delay_in_min = 0` must get `arr_delay` NULL, `delayed` NULL, `canceled` true → Task 2 (`test_canceled_stop_is_not_punctual`).
3. An EVA with leading zero must join db-stations by 7-digit `id` and by `additionalIds`; unmatched EVAs stay in `stations` with `matched = false` and are counted in the Datenqualität tab → Task 3 (`test_eva_join_uses_id_and_additional_ids`).
4. An unknown or operator-coded `train_type` (e.g. `HLB`) must become `Regionalverkehr`; the app's four categories must cover 100 % of stops → Task 2 (`test_category_mapping`).
5. A sidebar filter combination with zero valid stops (e.g. Fernverkehr at a small station) must render the placeholder "Keine Daten für diese Auswahl", never a traceback or a division by zero → Task 6 (`test_kpis_on_empty_frame`) and Task 7 (placeholder helper used by every render).

---

### Task 1: Project setup, schema check, raw download

**Files:**
- Modify: `pyproject.toml` (dev group), `.gitignore`, `README.md`
- Create: `etl/__init__.py`, `etl/schema.py`, `tests/__init__.py`, `tests/conftest.py`, `tests/test_schema.py`

**Interfaces:**
- Produces: `etl.schema.EXPECTED_COLUMNS: dict[str, str]` (column → DuckDB type as listed in Data facts); `etl.schema.check_schema(path: Path) -> list[str]` (empty list = OK; otherwise strings `"missing: <col>"`, `"type: <col> expected <t> got <u>"`); `python -m etl.schema <parquet>...` prints one line per file and exits 1 on any problem.
- Produces: `tests/conftest.py` fixture `raw_month(tmp_path) -> Path` writing a parquet file with the exact raw schema (pyarrow, `timestamp[ns]`) and these rows: ride R1 (`RE`, line `10`, destination `Frankfurt (Main) Hbf`) with pos 1 origin (arrival fields NULL, departure 2025-12-25 08:00 planned, 08:03 change), pos 2 (arrival planned 08:20, change 08:30; departure 08:21/08:31), pos 3 cancelled (`arrival_is_canceled` true, `delay_in_min` 0, arrival planned 08:40, change 08:40); one `ICE` stop (line_number NULL, train_number `123`) at eva `08000284` on 2025-11-01 17:05 planned / 17:04 change (early arrival; Allerheiligen, a holiday in Bayern only); one `HLB` stop at eva `08089028` with arrival 2025-11-01 09:00 planned / 09:02 change (Berlin, no holiday); one `S` stop and one `Bus` stop that are origin stops (position 1, departure timestamps only); one `RB` row with `has_plan_record` false and all four plan/change timestamps NULL. Every single-stop row has its own ride id and `train_line_station_num` 1. Give each row a unique `id`, eva values from {`08000284`, `08089028`, `08099999`}, `time` = the departure change timestamp where present, else the arrival change timestamp, else 2025-12-04 12:00 (never NULL).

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

def test_fixture_passes_schema_check(raw_month):
    assert check_schema(raw_month) == []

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

- [ ] **Step 6: Rename the branch and make the first commit**

```bash
git symbolic-ref HEAD refs/heads/main
git add .gitignore .python-version README.md pyproject.toml uv.lock requirements.txt notes.md CSTAT_Project.pdf CSTAT_Project.pptx docs etl tests app data/processed/.gitkeep data/raw/.gitkeep
git commit -m "chore: project scaffold, spec, plan and raw schema check"
```

- [ ] **Step 7: Start the raw download in the background (4.3 GB) and fetch the station file**

```bash
uv run hf download piebro/deutsche-bahn-data --repo-type dataset --include "monthly_processed_data/data-2025-1[12].parquet" --include "monthly_processed_data/data-2026-*.parquet" --local-dir data/raw
curl -L -o data/raw/db-stations-full.ndjson https://unpkg.com/db-stations@5.0.2/full.ndjson
```

Run the `hf download` in the background; it skips the October file already present. Add both commands to the README section "Daten neu aufbereiten".

- [ ] **Step 8: Check all 12 raw files once the download has finished**

Run: `uv run python -m etl.schema data/raw/monthly_processed_data/data-*.parquet`
Expected: 12 lines ending in `OK`, exit code 0. If a 2025 or early-2026 file reports a type difference (the dataset notes schema changes during 2026), record it in the plan's Data facts and widen `EXPECTED_COLUMNS` to accept both types for that column before continuing with Task 5.

- [ ] **Step 9: Commit**

```bash
git add README.md etl/schema.py
git commit -m "feat(etl): schema check over all raw months"
```

### Task 2: Per-month transform (raw → interim)

**Files:**
- Create: `etl/transform.py`
- Test: `tests/test_transform.py`

**Interfaces:**
- Produces: `FERNVERKEHR: frozenset[str] = {"ICE","IC","EC","ECE","IR","RJ","RJX","NJ","EN","TGV","FLX","D","EUR"}`, `BUS: frozenset[str] = {"BUS","SEV","BSV","BV","BVS"}`, `CATEGORIES = ["Fernverkehr","Regionalverkehr","S-Bahn","Bus/SEV"]`.
- Produces: `category_sql(col: str = "train_type") -> str` (DuckDB CASE on `upper(col)`: FERNVERKEHR → Fernverkehr; `'S'` or regex `^S[0-9]+$` → S-Bahn; BUS → Bus/SEV; else Regionalverkehr).
- Produces: `holiday_dates(years: Iterable[int]) -> list[datetime.date]` (nationwide `holidays.country_holidays("DE", years=years)`); `STATE_CODES: dict[str, str]` mapping the 16 `holidays` subdivision codes to the state names used by db-stations (`{"BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg", "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen", "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein", "TH": "Thüringen"}`); `holiday_table(years: Iterable[int]) -> pd.DataFrame` with columns `date`, `federal_state` (one row per state holiday incl. the nationwide ones, from `holidays.country_holidays("DE", subdiv=code, years=years)` per code).
- Produces: `build_interim(raw_path: Path, out_path: Path, month: str, holidays: list[datetime.date]) -> int` (rows written). Interim columns: id, eva, station_name, train_type, train_category, line_key, ride_id, route_pos (SMALLINT), time, planned_ts (`coalesce(arrival_planned_time, departure_planned_time, time)`), date (DATE of planned_ts), month (the parameter), hour (TINYINT of planned_ts), weekday (TINYINT `isodow(planned_ts)`), is_holiday_national, arr_delay (SMALLINT, NULL unless both arrival timestamps present and not canceled), dep_delay (SMALLINT, same rule with departure timestamps), delayed (BOOLEAN, NULL when arr_delay NULL), canceled, prev_dep_delay (SMALLINT, `lag(dep_delay) over (partition by ride_id order by route_pos)`), is_replacement, is_additional, has_plan_record. Written with `COPY ... TO ... (FORMAT parquet, COMPRESSION zstd)`. Set `preserve_insertion_order = false` on the connection.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_transform.py
import datetime as dt
import duckdb
import pandas as pd
from etl.transform import STATE_CODES, build_interim, category_sql, holiday_dates, holiday_table

def interim(raw_month, tmp_path) -> pd.DataFrame:
    out = tmp_path / "stops-2025-12.parquet"
    build_interim(raw_month, out, "2025-12", holiday_dates([2025]))
    return duckdb.sql(f"select * from '{out.as_posix()}' order by ride_id, route_pos").df()

def test_origin_stop_has_null_delay(raw_month, tmp_path):
    r1 = interim(raw_month, tmp_path).query("ride_id == 'R1'")
    origin = r1[r1.route_pos == 1].iloc[0]
    assert pd.isna(origin.arr_delay) and pd.isna(origin.delayed) and origin.dep_delay == 3

def test_arrival_delay_and_prev_departure_delay(raw_month, tmp_path):
    r1 = interim(raw_month, tmp_path).query("ride_id == 'R1'")
    second = r1[r1.route_pos == 2].iloc[0]
    assert second.arr_delay == 10 and second.delayed and second.prev_dep_delay == 3
    assert second.hour == 8 and second.weekday == 4 and second.is_holiday_national  # 2025-12-25 is a Thursday

def test_canceled_stop_is_not_punctual(raw_month, tmp_path):
    third = interim(raw_month, tmp_path).query("ride_id == 'R1' and route_pos == 3").iloc[0]
    assert third.canceled and pd.isna(third.arr_delay) and pd.isna(third.delayed)

def test_category_mapping():
    df = pd.DataFrame({"train_type": ["ICE", "HLB", "S", "s41", "Bus", "SEV", "RE", "ÖBA"]})
    got = duckdb.sql(f"select {category_sql()} as c from df").df()["c"].tolist()
    assert got == ["Fernverkehr", "Regionalverkehr", "S-Bahn", "S-Bahn", "Bus/SEV", "Bus/SEV", "Regionalverkehr", "Regionalverkehr"]

def test_line_key_and_types(raw_month, tmp_path):
    df = interim(raw_month, tmp_path)
    assert df.query("ride_id == 'R1'").line_key.iloc[0] == "RE 10 -> Frankfurt (Main) Hbf"
    assert str(df.arr_delay.dtype) in ("Int16", "int16", "float64")  # SMALLINT with NULLs
    assert (df.month == "2025-12").all() and df.eva.str.len().eq(8).all()
    assert df.query("has_plan_record == False").planned_ts.notna().all()

def test_holidays_national_and_state():
    assert dt.date(2026, 10, 3) in holiday_dates([2026])
    assert dt.date(2026, 11, 1) not in holiday_dates([2026])  # Allerheiligen is regional
    t = holiday_table([2025])
    assert len(STATE_CODES) == 16 and set(t.federal_state) == set(STATE_CODES.values())
    assert ("2025-11-01", "Bayern") in set(zip(t.date.astype(str), t.federal_state))
    assert ("2025-11-01", "Berlin") not in set(zip(t.date.astype(str), t.federal_state))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_transform.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'etl.transform'`.

- [ ] **Step 3: Implement `etl/transform.py`**

Register the holiday list as a DuckDB table (`con.register("holidays", pd.DataFrame({"date": ...}))`) and left join on `date`. The early-arrival ICE row must yield `arr_delay = -1` (no clipping in the ETL).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_transform.py -v`
Expected: 6 passed.

- [ ] **Step 5: Smoke-run on the real October file and record timing**

Run: `uv run python -c "from pathlib import Path; from etl.transform import *; print(build_interim(Path('data/raw/monthly_processed_data/data-2026-10.parquet'), Path('data/interim/stops-2026-10.parquet'), '2026-10', holiday_dates([2026])))"`
Expected: prints 15211477; then `uv run python -c "import duckdb; print(duckdb.sql(\"select count(*) n, count(arr_delay) valid, avg(arr_delay) mean, avg(cast(delayed as int)) share from 'data/interim/stops-2026-10.parquet'\"))"` shows valid ≈ 13.5 M, mean ≈ 3.15, share ≈ 0.16.

- [ ] **Step 6: Commit**

```bash
git add etl/transform.py tests/test_transform.py
git commit -m "feat(etl): per-month transform with arrival delay, categories, holidays"
```

### Task 3: Station coordinates and station table

**Files:**
- Create: `etl/stations.py`
- Test: `tests/test_stations.py`, fixture `stations_ndjson(tmp_path) -> Path` in `tests/conftest.py`

**Interfaces:**
- Produces: `load_station_index(ndjson_path: Path) -> pd.DataFrame` with columns `eva_key` (int64; one row per `id` and per entry of `additionalIds`), `name`, `lat`, `lon`, `category` (Int8), `federal_state`; read with `duckdb.read_ndjson(path, maximum_object_size=4_000_000)`; duplicates on `eva_key` keep the first.
- Produces: `build_stations(interim_glob: str, index: pd.DataFrame, n_major: int = 100) -> pd.DataFrame` with the `stations` bundle columns (eva, name, lat, lon, category, federal_state, n_stops, is_major, matched). `name` is the most frequent `station_name` in the interim data (not the db-stations name); `is_major` = top `n_major` by `n_stops`; join via `cast(eva as bigint) = eva_key`.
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

def test_eva_join_uses_id_and_additional_ids(raw_month, stations_ndjson, tmp_path):
    build_interim(raw_month, tmp_path / "stops-2025-12.parquet", "2025-12", holiday_dates([2025]))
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

Run: `uv run python -c "from etl.stations import *; st = build_stations('data/interim/stops-2026-10.parquet', load_station_index(__import__('pathlib').Path('data/raw/db-stations-full.ndjson'))); print(len(st), st.matched.mean(), st[~st.matched].n_stops.sum() / st.n_stops.sum()); print(st[~st.matched].nlargest(5, 'n_stops'))"`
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
- Produces: `register(con: duckdb.DuckDBPyConnection, interim_glob: str, stations: pd.DataFrame, holidays_by_state: pd.DataFrame) -> None` creating views `stops` (interim left-joined with `stations` on eva, adding `is_major`, `station_category` and `federal_state`, then left-joined with `holidays_by_state` on (`date`, `federal_state`); `is_holiday = is_holiday_national OR holiday row present`) and `stations`.
- Produces one function per bundle table, each `(con) -> pd.DataFrame` with exactly the columns of the Bundle schema: `agg_station_month_type`, `agg_station_hour`, `agg_major_hour_weekday_type`, `agg_hour_weekday_type`, `agg_daily_type`, `agg_line_route(con, min_stops: int = 6000)`, `agg_line_kpi(con, min_stops: int = 6000)`, `agg_station_kpi`, `data_quality(con, months: list[str])`, `stops_sample(con, months: list[str], per_month: int = 50000)`.
- Produces: `MEASURES_SQL: str` = `"count(*) as n_stops, count(arr_delay) as n_valid, coalesce(sum(arr_delay), 0) as sum_delay, count_if(delayed) as n_delayed, count_if(canceled) as n_canceled"` reused by every aggregate.
- `data_quality`: `hours_with_data = count(distinct date_trunc('hour', time))`, `hours_expected = days in month × 24`, `n_duplicate_ids = count(*) - count(distinct id)`, `n_no_plan = count_if(not has_plan_record)`, `n_no_arrival = count_if(arr_delay is null and not canceled)`.
- `stops_sample`: per month `select ... from stops where month = ? order by hash(id) limit per_month`, concatenated; `p50_delay`/`p90_delay` use `quantile_cont(arr_delay, 0.5)` / `0.9`.
- `agg_line_route`: station_name per (line_key, route_pos) = `mode(station_name)`; lines selected by `having count(*) >= min_stops` over the whole period; output ordered by `line_key, route_pos`; `agg_line_kpi.delay_gain` = mean arr_delay at `max(route_pos)` minus at `route_pos = 2` (NULL if either side has `n_valid < 30`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_aggregate.py
import duckdb
import pytest
from etl import aggregate as ag
from etl.stations import build_stations, load_station_index
from etl.transform import build_interim, holiday_dates, holiday_table

@pytest.fixture
def con(raw_month, stations_ndjson, tmp_path):
    build_interim(raw_month, tmp_path / "stops-2025-12.parquet", "2025-12", holiday_dates([2025]))
    glob = (tmp_path / "stops-*.parquet").as_posix()
    st = build_stations(glob, load_station_index(stations_ndjson), n_major=2)
    c = duckdb.connect()
    ag.register(c, glob, st, holiday_table([2025]))
    return c

def test_state_holiday_applies_by_station(con):
    df = con.sql("select eva, is_holiday, is_holiday_national from stops where date = date '2025-11-01'").df().set_index("eva")
    assert bool(df.loc["08000284", "is_holiday"]) and not bool(df.loc["08089028", "is_holiday"])  # Bayern vs Berlin
    assert not df.is_holiday_national.any()

def test_station_month_measures_are_additive(con):
    df = ag.agg_station_month_type(con)
    tot = df[["n_stops", "n_valid", "n_delayed", "n_canceled"]].sum()
    assert tot.n_stops == 8 and tot.n_valid == 3 and tot.n_delayed == 1 and tot.n_canceled == 1
    assert set(df.columns) == {"eva", "month", "train_category", "n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"}

def test_line_route_threshold_and_mode_station(con):
    assert ag.agg_line_route(con, min_stops=100).empty
    route = ag.agg_line_route(con, min_stops=3)
    assert route.line_key.unique().tolist() == ["RE 10 -> Frankfurt (Main) Hbf"]
    assert route.route_pos.tolist() == [1, 2, 3] and {"p50_delay", "p90_delay"} <= set(route.columns)

def test_data_quality_counts(con):
    dq = ag.data_quality(con, ["2025-12"]).iloc[0]
    assert dq.hours_expected == 31 * 24 and dq.n_canceled == 1 and dq.n_no_plan == 1 and dq.n_duplicate_ids == 0

def test_stops_sample_is_capped_and_deterministic(con):
    a = ag.stops_sample(con, ["2025-12"], per_month=5)
    b = ag.stops_sample(con, ["2025-12"], per_month=5)
    assert len(a) == 5 and a.id.tolist() == b.id.tolist()
    assert {"is_major", "station_category", "prev_dep_delay", "line_key"} <= set(a.columns)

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
Expected: 6 passed.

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
- Produces: `write_bundle(tables: dict[str, pd.DataFrame], out_dir: Path) -> dict[str, int]` (bytes per written parquet, zstd, `pyarrow` writer); `check_bundle(out_dir: Path, max_file: int = 25 * 1024 * 1024, max_total: int = 50_000_000) -> list[str]` (problems; empty = OK); `write_manifest(out_dir: Path, months: list[str], rows_raw: int, sizes: dict[str, int], rows: dict[str, int], unmatched: dict) -> None`; `main(argv: list[str] | None = None) -> int`.
- CLI: `uv run python -m etl.build --raw data/raw/monthly_processed_data --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10 [--skip-interim]`. `--months` takes first and last month inclusive; `--skip-interim` reuses existing interim files. The run prints per-month row counts, each table's rows and bytes, and the `check_bundle` result, exit 1 on problems.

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

`main` order: resolve months → `build_interim` per missing file (skip existing when `--skip-interim`) → `build_stations` → `register(con, glob, stations, holiday_table(years))` → every aggregate → `write_bundle` → `check_bundle` → `write_manifest`. Use one DuckDB connection with `SET preserve_insertion_order = false` and `SET temp_directory = '<interim>/tmp'`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_build.py -v`
Expected: 2 passed.

- [ ] **Step 5: Build the real bundle (requires the Task 1 download to be complete)**

Run: `uv run python -m etl.build --raw data/raw/monthly_processed_data --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10` (run in the background; expect 15–40 minutes).
Expected: 12 interim files, 11 parquet tables + `manifest.json` in `data/processed/`, `check_bundle` OK, total well under 50 MB (estimate 12–20 MB). If `stops_sample.parquet` exceeds 20 MB, rerun with `per_month` lowered to 30,000 (expose `--sample-per-month`).

- [ ] **Step 6: Sanity-check the bundle**

Run: `uv run python -c "import duckdb; print(duckdb.sql(\"select month, n_stops, hours_with_data, hours_expected from 'data/processed/data_quality.parquet' order by 1\")); print(duckdb.sql(\"select train_category, sum(n_valid) n, sum(sum_delay)/sum(n_valid) mean, sum(n_delayed)/sum(n_valid) share from 'data/processed/agg_station_month_type.parquet' group by 1\"))"`
Expected: 12 months; July 2026 shows the largest gap (dataset notes 102 missing hours); Fernverkehr mean delay clearly above S-Bahn; no category missing.

- [ ] **Step 7: Commit the bundle**

```bash
git add etl/build.py tests/test_build.py README.md data/processed
git commit -m "feat(etl): build CLI and committed data bundle 2025-11..2026-10"
```

### Task 6: App data loader and filter helpers

**Files:**
- Create: `app/loader.py`, `app/requirements.txt`
- Test: `tests/test_loader.py`, fixture `bundle_dir(tmp_path) -> Path` in `tests/conftest.py` (runs the Task 2–5 pipeline on the fixtures with `min_stops=3`, `per_month=5`, `n_major=2` and `write_bundle` + `write_manifest`)

**Interfaces:**
- Produces: `TABLES: list[str]` (the 11 parquet table names), `CATEGORIES`, `DELAY_THRESHOLD = 6`, `WEEKDAY_LABELS = ["Mo","Di","Mi","Do","Fr","Sa","So"]`.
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
    assert b["manifest"]["months"] == ["2025-12"] and len(b["stations"]) == 3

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

### Task 7: App skeleton, global filters, Überblick tab

**Files:**
- Create: `app/app.py`, `app/charts.py`, `app/www/style.css`
- Test: `tests/test_app.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: `loader` (Task 6).
- Produces in `app/charts.py`: `CATEGORY_COLORS: dict[str, str]` (one colour per category), `DELAY_SCALE: list[str]` (sequential, light to dark red), `base_layout(fig: go.Figure, title: str | None = None) -> go.Figure` (German hover/axis fonts, margins, `template="plotly_white"`), `empty_figure(message: str = "Keine Daten für diese Auswahl") -> go.Figure`, `station_map(df: pd.DataFrame, color: str = "share_delayed", title: str = "") -> go.Figure` (`px.scatter_mapbox`, size `n_stops` with `size_max=18`, zoom 5, center lat 51.1 lon 10.4, hover `name`, `n_stops`, `mean_delay`, `share_delayed`).
- Produces in `app/app.py`: `bundle = reactive.value(None)` filled once per session by `@reactive.effect async def _load()`; `@reactive.calc def tables()` = `req(bundle())`; `@reactive.calc def months_selected()` and `categories_selected()`; a helper `def figure_or_placeholder(df: pd.DataFrame, build: Callable[[pd.DataFrame], go.Figure]) -> go.Figure` returning `empty_figure()` when `df` is empty, or when a column `n_valid` is present and sums to 0.
- Page: `ui.page_opts(title="Zugverspätungen explorieren", fillable=False, lang="de")`; sidebar `@render.ui def filters()` rendering `ui.input_selectize("months", "Monate", choices=months, selected=months, multiple=True)` and `ui.input_checkbox_group("categories", "Zugkategorie", choices=CATEGORIES, selected=CATEGORIES)` once the bundle is loaded, otherwise `ui.p("Lade Daten …")`; a `ui.p` note with the data period from `manifest`.
- Überblick tab: three `ui.value_box` KPIs (Pünktlichkeit = `fmt_pct(share_punctual)`, Verspätung im Mittel/Median: mean from the filtered `agg_station_month_type`, median from the filtered `stops_sample`, Ausfallquote `fmt_pct(share_canceled)`), the map (`ratios(filtered agg_station_month_type, ["eva"])` merged with `stations[matched]`, colour selectable via `ui.input_radio_buttons("map_color", ..., {"share_delayed": "Anteil verspätet", "mean_delay": "Ø Verspätung"})`), and a `ui.markdown` intro (two sentences: question the app answers, data period, `verspätet` = ≥ 6 min).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_charts.py
import pandas as pd
import plotly.graph_objects as go
from charts import CATEGORY_COLORS, empty_figure, station_map
from loader import CATEGORIES

def test_category_colors_cover_all_categories():
    assert set(CATEGORY_COLORS) == set(CATEGORIES)

def test_station_map_builds_figure():
    df = pd.DataFrame({"name": ["A"], "lat": [52.5], "lon": [13.4], "n_stops": [10], "n_valid": [8], "mean_delay": [2.0], "share_delayed": [0.1]})
    fig = station_map(df)
    assert isinstance(fig, go.Figure) and fig.layout.mapbox.style == "open-street-map"

def test_empty_figure_has_message():
    assert "Keine Daten" in empty_figure().layout.annotations[0].text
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
    assert r.status_code == 200 and "Zugverspätungen explorieren" in r.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_charts.py tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError` for `charts` and `FileNotFoundError`/import error for `app/app.py`.

- [ ] **Step 3: Implement `app/charts.py` (constants, base_layout, empty_figure, station_map), `app/www/style.css` (value-box and sidebar spacing only), `app/app.py` (skeleton with the sidebar, the Überblick tab and empty `ui.nav_panel` placeholders for the other tabs, each containing `ui.p("Folgt.")`)**

Load the `dataviz` skill before choosing the palette values. Include the CSS with `ui.include_css(Path(__file__).parent / "www" / "style.css")`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all tests pass (Tasks 1–7).

- [ ] **Step 5: Run the app locally and check it in the built-in browser**

Create `.claude/launch.json` with `{"version":"0.0.1","configurations":[{"name":"app","runtimeExecutable":"uv","runtimeArgs":["run","shiny","run","app/app.py","--port","8000"],"port":8000}]}` (gitignore `.claude/`). Start it with `preview_start` name `app`.
Expected: sidebar shows the 12 months and 4 categories, three KPI boxes show numbers (Pünktlichkeit roughly 80–85 %), the map shows ~5,000 points over Germany; deselecting all months shows the placeholder, not an error.

- [ ] **Step 6: Commit**

```bash
git add app/app.py app/charts.py app/www/style.css tests/test_app.py tests/test_charts.py .gitignore
git commit -m "feat(app): skeleton with global filters and Überblick tab"
```

### Task 8: GitHub Pages workflow and public repository

**Files:**
- Create: `.github/workflows/pages.yml`
- Modify: `README.md` (section "Online-Version")

**Interfaces:**
- Consumes: `app/` (Task 7), `data/processed/` (Task 5).
- Produces: a Pages deployment at `https://t-groessl.github.io/<repo>/` built by `uvx shinylive@0.8.13 export app site` and `mkdir -p site/data && cp data/processed/*.parquet data/processed/manifest.json site/data/`, with `actions/checkout@v4`, `astral-sh/setup-uv@v6`, `actions/upload-pages-artifact@v3` (path `site`), deploy job `actions/deploy-pages@v4` (environment `github-pages`), permissions `contents: read`, `pages: write`, `id-token: write`, concurrency group `pages`, triggers `push` on `main` and `workflow_dispatch`.

- [ ] **Step 1: Export locally and check the browser build**

Run: `uv run shinylive export app site && mkdir -p site/data && cp data/processed/* site/data/` then add a launch entry `{"name":"site","runtimeExecutable":"uv","runtimeArgs":["run","python","-m","http.server","8080","-d","site"],"port":8080}` and open it with `preview_start`. Add `site/` to `.gitignore`.
Expected: the app loads in the browser pane (first load up to ~60 s), the filters appear after "Lade Daten …", KPIs and the map show the same numbers as the local run. Any `ModuleNotFoundError` here means an import outside the allowed runtime set.

- [ ] **Step 2: Write `.github/workflows/pages.yml` and the README section**

README gets: the link placeholder, what the online version is (same code, runs in the browser, first load slow), and that the local run stays the primary way.

- [ ] **Step 3: Create the public repository (Tobias) and enable Pages**

Ask Tobias to run, from `D:\Projects\CSTAT`:

```bash
"/c/Program Files/GitHub CLI/gh.exe" repo create zugverspaetung-eda --public --source . --push
```

Then run: `"/c/Program Files/GitHub CLI/gh.exe" api --method POST repos/t-groessl/zugverspaetung-eda/pages -f build_type=workflow` and, if the push happened before Pages was enabled, `"/c/Program Files/GitHub CLI/gh.exe" workflow run pages.yml`.

- [ ] **Step 4: Verify the deployment**

Run: `"/c/Program Files/GitHub CLI/gh.exe" run watch --exit-status` (pick the latest run id from `gh run list`), then open `https://t-groessl.github.io/zugverspaetung-eda/` in the built-in browser.
Expected: workflow green (build ≈ 1 min with the bundle, deploy ≈ 20 s), app loads, map renders, no console errors about `/data/` fetches.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/pages.yml README.md .gitignore
git commit -m "ci: deploy Shinylive export to GitHub Pages"
git push
```

### Task 9: Zeitmuster tab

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

### Task 10: Bahnhöfe & Linien tab

**Files:**
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_charts.py`

**Interfaces:**
- Consumes: `agg_station_kpi`, `agg_station_month_type`, `agg_station_hour`, `agg_major_hour_weekday_type`, `agg_line_route`, `agg_line_kpi`, `stations`.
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

Run: `uv run pytest -v` → all pass. Browser: pick "Berlin Ostkreuz" (must have a profile, from the `additionalIds` match), pick an ICE line and see delay grow along the route, brush an axis in the parcoords.

- [ ] **Step 5: Commit**

```bash
git add app/app.py app/charts.py tests/test_charts.py
git commit -m "feat(app): Bahnhöfe & Linien tab with route propagation and parallel coordinates"
```

### Task 11: Zusammenhänge tab (Cramér's V, η², IV/WoE, mosaic, scatter)

**Files:**
- Create: `app/stats.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_stats.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: `stops_sample` filtered by months/categories, valid rows only (`delayed` not NULL).
- Produces in `app/stats.py`: `hour_band(hour: pd.Series) -> pd.Series` with ordered categories `"Nacht (0–5)"`, `"Morgen (6–9)"`, `"Tag (10–15)"`, `"Abend (16–19)"`, `"Spätabend (20–23)"`; `FACTORS: dict[str, str]` = `{"train_category": "Zugkategorie", "hour_band": "Tageszeit", "weekday": "Wochentag", "month": "Monat", "is_holiday": "Feiertag (im Bundesland)", "station_category": "Bahnhofskategorie", "is_major": "Großer Bahnhof", "prev_delayed": "Vorheriger Halt verspätet"}`; `prepare_factors(df: pd.DataFrame) -> pd.DataFrame` (adds `hour_band`, `prev_delayed` = `prev_dep_delay >= 6` as `"ja"/"nein"/"unbekannt"`, casts factor columns to string with missing values as `"unbekannt"`); `cramers_v(x: pd.Series, y: pd.Series) -> float` (chi² computed with numpy from `pd.crosstab`: `expected = outer(row sums, col sums) / n`, summed over cells with `expected > 0`; result `sqrt(chi2 / (n * (min(r, c) - 1)))`, `0.0` when either variable has fewer than two levels; no scipy); `correlation_ratio(groups: pd.Series, values: pd.Series) -> float` (η² = between-group sum of squares / total); `woe_iv(factor: pd.Series, target: pd.Series) -> tuple[pd.DataFrame, float]` (columns `level`, `n`, `n_delayed`, `share_delayed`, `woe`, `iv`; 0.5 Laplace smoothing on both counts; event = delayed); `association_table(df: pd.DataFrame) -> pd.DataFrame` (one row per FACTORS key: `factor`, `label`, `cramers_v`, `eta2` against `arr_delay`, `iv`, sorted by `cramers_v` desc); `contingency(df: pd.DataFrame, factor: str) -> pd.DataFrame` (crosstab factor × delayed with counts).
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

### Task 12: Cluster tab

**Files:**
- Create: `app/cluster.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_cluster.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: `agg_station_hour`, `stations`, `agg_station_kpi`.
- Produces in `app/cluster.py`: `profile_matrix(agg_station_hour: pd.DataFrame, min_stops: int = 5000, mode: str = "absolut") -> pd.DataFrame` (index `eva`, columns 0–23 = `share_delayed` per hour; stations with `n_valid` sum ≥ `min_stops`; missing hours filled with the station's mean; `mode="relativ"` subtracts the row mean); `cluster_stations(profiles: pd.DataFrame, k: int, method: str = "kmeans") -> pd.Series` (labels 0..k−1 indexed by `eva`; `KMeans(n_clusters=k, n_init=10, random_state=0)` or `AgglomerativeClustering(n_clusters=k, linkage="ward")`); `pca_2d(profiles: pd.DataFrame) -> tuple[pd.DataFrame, list[float]]` (columns `pc1`, `pc2`, explained variance ratios); `cluster_summary(profiles, labels, stations_kpi) -> pd.DataFrame` (cluster, n_stations, mean share_delayed, three example station names with the most stops).
- Produces in `app/charts.py`: `pca_scatter(df: pd.DataFrame) -> go.Figure` (`pc1`, `pc2`, colour `cluster` as string, hover `name`), `cluster_profiles(profiles: pd.DataFrame, labels: pd.Series) -> go.Figure` (mean profile per cluster, x hour), `cluster_map(df: pd.DataFrame) -> go.Figure` (reuse `station_map` with discrete colour by `cluster`).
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

### Task 13: Datenqualität and Über tabs

**Files:**
- Modify: `app/app.py`, `app/charts.py`, `README.md`
- Test: `tests/test_charts.py`

**Interfaces:**
- Consumes: `data_quality`, `stations`, `manifest`.
- Produces in `app/charts.py`: `dq_bars(df: pd.DataFrame, value: str, title: str) -> go.Figure` (x `month`, bars; for `missing_hours` = `hours_expected − hours_with_data`).
- Datenqualität tab: `render.data_frame` of `data_quality` with derived columns `missing_hours`, `share_canceled`, `share_replacement`, `share_no_plan`, `share_no_arrival` (formatted); three `dq_bars` (fehlende Stunden, Ausfallquote, Anteil ohne Planeintrag); a card "Bahnhöfe ohne Koordinaten" with `unmatched_stations` count and stop share from `manifest` and a list of the five largest unmatched stations from `stations`; a `ui.markdown` list of limitations in German (missing hours per the dataset notes; `hours_expected` is days × 24 on naive local timestamps, so the DST switch makes March show one hour short and October one hour doubled; cancelled stops carry no delay; no delay causes; departure vs arrival delay; origin stops without arrival; holidays by federal state of the station, nationwide only where the station is unmatched; sample vs aggregates).
- Über tab: `ui.markdown` with purpose, data source and licence lines (Deutsche Bahn via piebro/deutsche-bahn-data, CC BY 4.0; station coordinates db-stations 5.0.2, CC BY 4.0), method glossary (Cramér's V, η², IV/WoE, Mosaikplot, Parallelkoordinaten, k-Means, Ward, PCA: one sentence each), definitions (verspätet ≥ 6 min, Ankunftsverspätung, Ausfall), period from `manifest`, link to the repository and the hosted version, author and module line.

- [ ] **Step 1: Write the failing chart test**

```python
def test_dq_bars():
    from charts import dq_bars
    df = pd.DataFrame({"month": ["2026-01"], "hours_with_data": [700], "hours_expected": [744]})
    fig = dq_bars(df.assign(missing_hours=df.hours_expected - df.hours_with_data), "missing_hours", "Fehlende Stunden")
    assert fig.data[0].y[0] == 44
```

- [ ] **Step 2: Run test to verify it fails, implement, run again**

Run: `uv run pytest tests/test_charts.py -v` → FAIL on import → implement → PASS.

- [ ] **Step 3: Check in the browser and update the README status line**

Expected: July 2026 shows the largest missing-hours bar; unmatched stations card shows 27 stations / 0.4 % (values from the manifest). README "Status" becomes a feature list with the tab names.

- [ ] **Step 4: Commit**

```bash
git add app/app.py app/charts.py tests/test_charts.py README.md
git commit -m "feat(app): Datenqualität and Über tabs"
```

### Task 14: Polish, install test, deploy check

**Files:**
- Modify: `app/app.py`, `app/www/style.css`, `README.md`, `requirements.txt`

- [ ] **Step 1: Consistency pass**

Every figure goes through `base_layout`; every tab has a one-sentence German intro (`ui.p`) saying what the view answers; the sidebar states the active period and the 6-minute definition; tab order and titles exactly: Überblick, Zeitmuster, Bahnhöfe & Linien, Zusammenhänge, Cluster, Datenqualität, Über. Remove the "Folgt." placeholders.

- [ ] **Step 2: Clean-environment install test on a second interpreter**

```bash
uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt
uv venv --seed --python 3.13 .venv-test && .venv-test/Scripts/python -m pip install -r requirements.txt && .venv-test/Scripts/python -m shiny run app/app.py --port 8001
```

Expected: install succeeds without compiling anything, app serves on 8001 and loads the bundle (check one tab in the browser pane via a second launch entry or `curl -s localhost:8001 | grep -c explorieren`). Remove `.venv-test` afterwards and add it to `.gitignore`.

- [ ] **Step 3: Shinylive deploy check**

Push, wait for the Pages workflow (`gh run watch --exit-status`), open the public URL in the built-in browser, walk through all seven tabs.
Expected: all tabs render; note the cold-load time in the README (open the link before the pitch).

- [ ] **Step 4: Full test run and commit**

Run: `uv run pytest -v` → all pass.

```bash
git add -A
git commit -m "chore: polish, install test on Python 3.13, README"
git push
```

### Task 15 (optional, only after Task 14): Vorhersage tab

**Files:**
- Create: `app/model.py`
- Modify: `app/app.py`, `app/charts.py`
- Test: `tests/test_model.py`

**Interfaces:**
- Consumes: `stops_sample` (valid rows), `prepare_factors` (Task 11).
- Produces: `fit_model(df: pd.DataFrame) -> tuple[Pipeline, dict[str, float]]` (`ColumnTransformer` one-hot on `train_category`, `hour_band`, `weekday`, `is_holiday`, `is_major`, `station_category` + numeric `prev_dep_delay` clipped to 0–60 with missing → 0 plus indicator; `LogisticRegression(max_iter=500, class_weight="balanced")`; 80/20 split `random_state=0`; metrics `auc`, `accuracy`, `n_train`); `coefficients(pipe: Pipeline) -> pd.DataFrame` (`feature`, `coef`, sorted by abs); `predict_one(pipe: Pipeline, **features) -> float` (probability delayed).
- Produces in `app/charts.py`: `coef_bars(df: pd.DataFrame, top: int = 20) -> go.Figure`.
- App: fit once in a `@reactive.calc` on the filtered sample; what-if form (category, Tageszeit, Wochentag, Feiertag, großer Bahnhof, Bahnhofskategorie, Verspätung am vorherigen Halt) with a `ui.value_box` showing the probability; AUC shown in the card header; one sentence that this is a descriptive, explainable model, not a forecast product.

- [ ] **Step 1: Write the failing tests** (`test_fit_model_returns_auc_above_chance` on 2,000 synthetic rows where `prev_dep_delay` drives `delayed`; `test_predict_one_moves_with_prev_delay`: probability at `prev_dep_delay=30` > at 0).
- [ ] **Step 2: Run to verify failure, implement `app/model.py`, the chart and the tab, run to pass.**
- [ ] **Step 3: Verify in both run modes (local and Shinylive export), commit `feat(app): optional Vorhersage tab`.**

### Task 16: Pitch outline

**Files:**
- Create: `docs/pitch.md`

- [ ] **Step 1: Write `docs/pitch.md`** (German): 7-minute storyline with timings (Problem 0:30, Daten und Definition 1:00, Überblick-Demo 1:00, Zeitmuster 1:00, Bahnhöfe & Linien 1:00, Zusammenhänge + Cluster 1:30, Datenqualität + Fazit 1:00), the exact click path per tab, three "Aha" numbers taken from the real bundle (fill in from the app), backup plan (open the Pages link before the talk, local run as fallback, screenshots folder `docs/screenshots/`), and the mapping from each course technique to the tab that shows it.
- [ ] **Step 2: Commit** `docs: pitch outline`.

---

## Self-review notes (2026-11-04)

- Spec coverage: §4 tables → Bundle schema (names refined; `agg_station_weekday` folded into `agg_major_hour_weekday_type`/`agg_hour_weekday_type`; `agg_line_kpi` added for the parallel coordinates); §6 tabs 1–8 → Tasks 7, 9, 10, 11, 12, 13, 15; §7 stack → Global Constraints; §8 M1 = Tasks 1–5, M2 = 6–9, M3 = 10–11, M4 = 12–13, M5 = 14, M6 = 16, M7 = 15; §12 risks → size check (Task 5), unmatched stations (Tasks 3, 13), install test on 3.13 (Task 14).
- Refinements over the spec, from the data checks: delay metric is the computed arrival delay, not `delay_in_min`; train categories are four with Regionalverkehr as the default; line keys carry the destination; station source is db-stations `full.ndjson` with `additionalIds`. Holidays follow spec §7 (state-level via the station's federal state) with a nationwide flag for the daily chart.
- Type consistency checked: `eva` string everywhere; measure column names identical in ETL (`MEASURES_SQL`), `ratios`, `kpis` and the chart inputs; `CATEGORIES` defined once in `etl.transform` and mirrored verbatim in `app.loader` (the app must not import `etl`).
