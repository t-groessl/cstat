# Zugverspätungen explorieren – Design (v1.0)

Date: 2026-11-04 · Author: Claude (proposal for Tobias) · Status: **approved by Tobias on 2026-11-04**, with the defaults recorded in §9

> **Amended 2026-11-26:** the start page is now a MapLibre map (`2026-11-26-map-first-design.md`). It replaces the Überblick tab in §6, the plotly map and "no custom JS" in §7, and parts of the table list in §4; that document wins where the two disagree.

## 1. Context

**Course.** DSKIM1000 *Computergestützte Statistik* (Master Angewandte Data Science und KI, Hochschule Stralsund): 6 ECTS, 180 h, 9.75 % of the final grade. The graded deliverable belongs to sub-module **DSKIM1010 Explorative Datenanalyse und Visualisierung** (Prof. Dr. Gero Szepannek, 3 ECTS / 2 SWS). Exam form for the module: *Experimentelle Arbeit, 60 Stunden*. The Studienordnung lists the sub-module's content as: computer-based EDA with a statistics tool, multivariate descriptive measures (correlation, Cramér's V, Information Value), graphical analysis (histograms, boxplots, scatterplots, barplots, mosaic plots, parallel coordinates), basic unsupervised learning.

**Official requirements (notes.md).** Shiny app in R or Python (Python chosen); runs without much installation effort; not a toy dataset but something that brings value to the user; interactive, appealing interface; visible effort is rewarded; ~7-minute elevator pitch; code quality secondary. Working assumption: the grader installs and runs the app on their own machine (that is what "without much installation effort" implies), so the install path and bundle size are graded, not just the demo.

**Priority when hours run short (my call):** course content list first (the named techniques in tabs 2–5), then install robustness, then interface polish, then extra practical value. The Studienordnung's content list is the closest thing to a rubric we have.

**Data.** `piebro/deutsche-bahn-data`: one row per train stop at German stations, 2024-07 to today, monthly parquet files. 2024-07 to 2025-10 cover the ~100 largest stations (~60 MB/month); 2025-11 onward cover all stations (~350–380 MB/month). 904 M rows in total, 5.3 GB processed. Key columns: `station_name`, `eva`, `train_type`, `train_number`, `line_number`, `final_destination_station`, `delay_in_min`, `time`, `arrival_planned_time`, `arrival_change_time`, `departure_planned_time`, `departure_change_time`, `arrival_is_canceled`, `departure_is_canceled`, `train_line_ride_id`, `train_line_station_num`, `is_additional_stop`, `is_replacement_train`, `has_plan_record`. Known issues: missing hours from API failures (up to 102 h in 2026-07), duplicate/skipped fetch windows, schema changes during 2026 (history was reprocessed), cancelled trains carry no delay, no delay causes. License CC BY 4.0, attribution "Deutsche Bahn" required.

## 2. Intent and the reframing

Tobias's slides (30.10.2026) frame the project as *Vorhersage von Zugverspätungen*. The sub-module that grades this work is about **exploration and visualization**; machine learning is a different module (DSKIM1100). The proposal therefore reframes the app:

- **Core: interactive exploration** of where, when and for whom delays happen, using the course's toolkit (distributions, multivariate measures, mosaic plots, parallel coordinates, clustering).
- **Prediction becomes one small tab** with a simple, explainable model, built on the features the exploration surfaces. It demonstrates that the exploration was useful, without dominating the app.

Value proposition for the user (traveller or analyst): *"Wann und wo muss ich mit welcher Verspätung rechnen – und warum?"* A traveller can check a station, line, hour and weekday before booking; an analyst can see how delay builds along a route and which factors matter.

## 3. Goals, non-goals, anti-goals

**Goals**
1. A working Shiny-for-Python app that starts with one command and no data download.
2. Real, recent DB data with obvious practical value.
3. Visibly thorough EDA that mirrors the sub-module's content list.
4. An appealing, interactive UI (German) that carries a 7-minute pitch.
5. Fits the 60-hour exam budget (about 45 h build + 10 h polish/pitch + buffer).

**Non-goals**: live DB API access, deployment/hosting, production-grade ML, tests beyond smoke checks (code quality is secondary per notes).

**Anti-goals** (failure even if it "works"): an app that needs gigabytes of data or a long setup; a model that overshadows the exploration; charts that are pretty but say nothing; misleading statistics (e.g. means on heavily skewed delays without showing the distribution).

## 4. Architecture: two stages

```
Stage A - ETL (developer runs once, offline)         Stage B - App (what the grader runs)
+------------------------------+                     +------------------------------+
| data/raw/*.parquet (GBs)     |   DuckDB queries    | data/processed/*.parquet     |
| from Hugging Face            | ------------------> | (< ~50 MB, committed)        |
|                              |   etl/build.py      |                              |
| + station coordinates (EVA)  |                     | Shiny for Python + plotly    |
| + holidays (package)         |                     | pandas/duckdb in memory      |
+------------------------------+                     +------------------------------+
```

**Stage A** produces a small set of aggregate tables plus a bounded sample:

| Table | Grain | Purpose |
|---|---|---|
| `stops_sample` | ~0.5–1 M individual stops, stratified by month/train type | distributions, boxplots, scatter, mosaic, IV/WoE, model training |
| `agg_station_hour_type` | station × hour × train category | time patterns, station profiles, clustering input |
| `agg_station_weekday` | station × weekday × train category | weekday patterns |
| `agg_station_month` | station × month | seasonality, trend |
| `agg_line_route` | line/train number × position in route | delay propagation along the route |
| `agg_station_kpi` | station | map, ranking (mean/median delay, share ≥ 6 min, cancellation share, stops) |
| `data_quality` | month × metric | missing hours, cancellation share, `has_plan_record` share |
| `stations` | station | name, EVA, lat/lon, category |

Delay definitions used throughout: arrival delay in minutes; *verspätet* = arrival ≥ 6 min late (DB's own punctuality threshold); cancelled stops reported separately, never as 0 delay.

**Stage B** is one code base that runs in two modes: locally with `shiny run` (reads the bundle from disk) and as a Shinylive export on GitHub Pages (fetches the same files from the site's own `data/` folder with `pyodide.http.pyfetch`). Filtering uses pandas and DuckDB, charts are plotly figures through shinywidgets. Every bundle file stays under 25 MiB so static hosts and git are happy.

## 5. Data scope (decision, see §9)

| Option | Period | Stations | Download | Pros | Cons |
|---|---|---|---|---|---|
| A | 2024-07 to 2025-10 (16 mo) | ~100 largest | ~1 GB | consistent panel, small | older, no network map |
| **B (recommended)** | 2025-11 to 2026-10 (12 mo) | all | ~4.3 GB | recent, full Germany map, one full year | months with known missing hours; large and small stations mixed |
| C | both (28 mo) | all recent + ~100-station panel for long-run | ~5.3 GB | most material, 2 winters | more ETL logic to explain |

Decision: **B**, approved. It gives the strongest "value to the user" and the best visuals (whole-network map). The ~100 biggest stations get the detailed cross-tabulations; all other stations get marginal aggregates only, which keeps the bundle small. C stays as a stretch if time allows.

*Refined 2026-11-19 (notebooks 02 and 03):* the all-station regime starts on 2025-11-03, so the window is 2025-11-03 to 2026-10-31 (178.4 M rows). Each stop gets a label class: copied plan times (a delay of 0 that was never measured), stale DB forecasts and Bus/SEV do not count as delay measurements, and rows without a train type are dropped. This needs the monthly change files as a second ETL input. Details and numbers are in the plan's Global Constraints and "Data facts (2026-11-05/06)".

## 6. App structure (tabs)

1. **Überblick** – KPIs (Pünktlichkeit ≤ 5 min, Median/Mittel, Ausfallquote), Germany map of stations coloured by delay share, global filters (period, train type, long-distance vs. regional).
2. **Zeitmuster** – hour × weekday heatmap, delay by month, by train type; histogram with the 6-min threshold and log scale; boxplots/violins per train type; day-of-year with holidays marked.
3. **Bahnhöfe & Linien** – ranking table; station profile (hourly curve, train mix); line profile: delay vs. position in route (propagation), parallel-coordinates plot comparing lines on several indicators.
4. **Zusammenhänge** – which factors relate to "verspätet": Cramér's V matrix between categorical factors and the delay flag, correlation ratio (eta squared) for delay minutes, Information Value / WoE bars per factor, mosaic plots (train type × delayed, weekday × delayed, hour band × delayed).
5. **Cluster** – k-means / hierarchical clustering of stations by their 24-h delay profile, PCA projection, clusters shown on the map ("basic unsupervised learning").
6. **Datenqualität** – how labels arise and where they fail: the collector's 6-hour rhythm and its gaps, the share of reported vs. stale vs. copied labels per month and per day (worst days), missing hours per month, cancellation and replacement shares, `has_plan_record`, duplicates; honest limitations.
7. **Vorhersage (klein)** – logistic regression (or small gradient boosting) for ≥ 6 min with features from tabs 2–4; coefficient/importance chart; "What-if" form (station, hour, weekday, train type, delay at previous stop). Built last; dropped if time is short.
8. **Über** – data source, CC BY 4.0 attribution, method notes.

Tabs 1–4 and 6 are the must-haves; 5 is strongly recommended (explicit course content); 7 is optional.

## 7. How it gets made (my calls)

- **Python 3.12** locally (`.python-version`), floor 3.11, dependencies pinned via `uv` (`uv.lock`) with a `requirements.txt` fallback for plain pip. Versions of the app's runtime packages are pinned to what Shinylive 0.10.16 / Pyodide 0.27.7 ship, so the local run and the browser build behave the same: pandas 2.2.3, DuckDB 1.1.2, pyarrow 18.1.0, scikit-learn 1.6.1, plotly 5.23.0, shiny 1.9, shinywidgets 0.8. No R installed.
- **Shiny for Python** (`shiny`, Express syntax, `page_navbar` + sidebar), **plotly** via `shinywidgets` for interactive charts, plotly `scatter_mapbox` with the free `open-street-map` style for maps (no token; `scatter_map` does not exist in plotly 5.23).
- **DuckDB** for the ETL over parquet (handles 350 MB files lazily) and for in-app aggregation; **pandas** as the in-app frame. **No polars anywhere**: its Pyodide build cannot read parquet and panics on arrow conversion (verified 2026-11-04).
- App runtime dependencies are only shiny, shinywidgets, plotly, pandas, duckdb, pyarrow, scikit-learn. Everything else (holidays, huggingface-hub, shinylive) is ETL/dev tooling; holiday flags are computed in the ETL and shipped in the bundle.
- **scikit-learn** for k-means, PCA, logistic regression. **holidays** for German public holidays (state-level), ETL only. School holidays and weather (DWD / Open-Meteo archive) are extensions, not in scope by default.
- Station coordinates: DB open-data station list (EVA number to lat/lon); to be verified in M1, with the raw station-data API responses in the dataset as fallback.
- UI language German, code and docs English. Charts follow one consistent palette; delay colours ordered (green to red).
- Visual style: light theme, one accent colour, Bootstrap via Shiny's default theme; no custom JS.

## 8. Milestones (about 55 h)

| # | Milestone | Done when | Est. |
|---|---|---|---|
| M0 | Setup (this) | repo, env, README, this doc | – |
| M1 | Data in | raw months downloaded, schema parity checked (2025-11 vs 2026-10), `etl/build.py` writes all tables in §4, bundle < 50 MB | 8 h |
| M2 | App skeleton + Überblick + Zeitmuster | app starts from a clean venv, map + heatmap + distributions interactive; the Shinylive export of the same code runs on GitHub Pages via the workflow | 10 h |
| M3 | Bahnhöfe & Linien + Zusammenhänge | route propagation, parallel coordinates, Cramér's V / IV / mosaic | 12 h |
| M4 | Cluster + Datenqualität | clustering tab with map, DQ tab | 8 h |
| M5 | Polish + install test + public link | clean-venv install on another machine, README, screenshots, GitHub Pages deploy green and load-tested | 6 h |
| M6 | Pitch | 7-min storyline, demo path, backup screenshots | 4 h |
| M7 | Optional: Vorhersage tab, weather | only if M1–M6 are done | 7 h |

Target set 2026-11-19: M1–M5 (about 90 % of the app) by early December 2026; M6 and the optional M7 in December/January; final deadline is the end of the exam period, 2027-02-12.

## 9. Decisions (approved 2026-11-04)

Tobias approved the proposal with its stated defaults. Items marked *assumed* were not answered explicitly and can be revisited without changing the architecture.

1. **Reframing**: EDA-first, prediction as a small optional tab (M7). Approved.
2. **Data scope**: option B, 2025-11 to 2026-10, all stations, detailed cross-tabs for the ~100 largest. Approved.
3. **Deadline and pitch date**: the professor allows until the end of the exam period (2027-01-18 to 2027-02-12); pitch date still unknown (stated 2026-11-19).
4. **Extensions**: none by default; prediction tab only after M1–M6 (*assumed*).
5. **Audience**: analyst-leaning tabs with a traveller entry point on the Überblick tab (*assumed*).
6. **Team**: solo (*assumed*).
7. **Written deliverable**: none beyond app and pitch, as far as Tobias knows (stated 2026-11-19; if one turns out to be required, add a 6–8 h milestone and cut M7).
8. **Handover channel**: public GitHub repository; the grader clones and runs locally, or opens the GitHub Pages link. Approved by choosing GitHub Pages.
9. **Hosting route**: Shinylive static build deployed to GitHub Pages by a GitHub Actions workflow (verified in §11). Consequence accepted: pandas + DuckDB data layer, package versions pinned to the Pyodide set (§7). Server-side hosting (Azure Container Apps, Posit Connect Cloud) is not pursued.

## 10. Left to the builder

Exact aggregation keys and bin edges, chart details, colour values, module layout of the code, which train categories to group (ICE/IC/EC as Fernverkehr; RE/RB/S as Nahverkehr), sampling strategy for `stops_sample`, how to present cancelled stops.

## 11. Hosting (checked 2026-11-04)

The local run stays the graded baseline. A public link is an addition. Findings from research and a throwaway Shinylive spike (scratchpad, not in the repo):

**Shinylive (app runs in the browser via Pyodide / WebAssembly, static hosting only)**

- Verified in the browser: Python 3.12.7, pandas 2.2.3, DuckDB 1.1.2 (`read_parquet` on a bundled file works), pyarrow 18.1, scikit-learn 1.6.1 (KMeans), plotly 5.23 via shinywidgets, runtime `pyfetch` of a parquet asset next to the site. Shiny inputs and outputs react normally.
- Not working: polars 1.18 in Pyodide 0.27.7 has no parquet reader and its `to_pandas` panics ("capacity overflow"). A browser build must use pandas + DuckDB for the data layer. To keep one codebase, the server/local variant should use the same.
- Version skew: Shinylive 0.10.16 ships plotly 5.23 (no `scatter_map`, use `scatter_mapbox` with the open-street-map style), pandas 2.2, scikit-learn 1.6. Pin local dependencies to these versions if this route is chosen.
- Size: exported site 126 MB in 94 files, largest file 16.5 MB (plotly wheel). Plus our data bundle. First load is slow (tens of seconds, then cached); open the app before the pitch starts.
- Data loading pattern for a bigger bundle: keep the parquet files as static assets next to the site and fetch them with `pyodide.http.pyfetch`, not inside `app.json`.

**Static hosts**

| Host | Limits that matter | Fit |
|---|---|---|
| Azure Static Web Apps (Free or Standard) | 250 / 500 MB per app, 15,000 files, 30 MB per request | **not available on this subscription**: the "Azure for Students" subscription has a policy allowing only Denmark East, Spain Central, Belgium Central, Poland Central and Sweden Central, and Static Web Apps exist only in Central US, East US 2, West US 2, West Europe and East Asia (checked 2026-11-04 with `az`) |
| Azure Storage static website (Sweden Central) | 5 PB per account, per-blob limits far above ours | **deployed and verified 2026-11-04**: the spike runs at https://cstatspike814486.z1.web.core.windows.net/ (resource group `rg-cstat-spike`, storage account `cstatspike814486`). Cost is storage at cents per month plus egress within Azure's free 100 GB/month. No CDN, so first load pulls ~60–80 MB straight from Sweden Central. Resource providers Microsoft.Storage had to be registered first; Microsoft.Web and Microsoft.App are still unregistered |
| Cloudflare Pages, Free | 25 MiB per file, 20,000 files, no stated total | fits as long as every data file stays under 25 MiB; the Cloudflare student offer is US-only and irrelevant here |
| GitHub Pages | 1 GB site, soft 100 GB/month bandwidth, 10 min deploy timeout, no per-file limit beyond git's 100 MB | fits; CDN-backed, HTTPS, URL `https://<user>.github.io/<repo>/`. Build the Shinylive export in a GitHub Actions workflow (upload-pages-artifact + deploy-pages) so the 126 MB runtime is never committed; only app source and the data bundle live in git. Git LFS files are not served, so keep data files as plain git files under 25 MiB each. Pages on a private repo needs GitHub Pro (Student Pack); a public repo also serves as the handover channel (decision 8). **Deployed and verified 2026-11-04**: throwaway repo `t-groessl/cstat-shinylive-spike`, live at https://t-groessl.github.io/cstat-shinylive-spike/ with every output working and the sub-path fetch resolving correctly. Workflow timings: build 20 s, deploy 16 s. Pages must be enabled with build type "workflow" before the first deploy (`gh api --method POST repos/<owner>/<repo>/pages -f build_type=workflow`), otherwise deploy-pages fails with 404. First cold load took roughly 40–70 s in the built-in browser; cached loads are fast. `gh` CLI 2.103 is installed and signed in. |

**Server hosts (full Shiny process, any stack)**

- Azure Container Apps: Docker image, WebSockets fine, scale-to-zero free grant; about 10 USD/month if kept always-on with minimum replicas 1 during the grading weeks. Pull the image from GitHub Container Registry.
- Posit Connect Cloud: free tier, deploys from GitHub with requirements.txt in about an hour; active-hour caps and sleeping on the free tier.
- Not viable: Vercel serverless (no WebSockets), Hugging Face Docker Spaces (paid plan), shinyapps.io (being closed to new apps).

## 12. Risks

- Bundle size creeping above ~50 MB: reduce sample, drop small-station crosses.
- Map coordinates unavailable for some EVA numbers: fall back to station-name matching, show counts of unmatched.
- Python 3.14 wheels for a dependency missing on the grader's machine: `requires-python >= 3.11`, uv picks a working interpreter; pip path tested on 3.12/3.13.
- Time: the 60 h budget is for the whole module; M7 is the first thing to cut.
