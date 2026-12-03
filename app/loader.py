"""Bundle loading and filter helpers, shared by both run modes.

Locally the bundle is read from data/processed; in the Shinylive build (Pyodide,
sys.platform == "emscripten") the same files are fetched from the site's data/ folder.
Only counts and sums are stored; ratios are computed here after filtering.
"""
import io
import json
import math
import sys
from pathlib import Path

import pandas as pd
# pandas loads pyarrow only inside read_parquet. Imported here, Shinylive sees it among the app's imports and
# fetches it again at startup when its preload download was reset (as it does for plotly); otherwise every
# read_parquet fails and the app can only show the "Daten nicht geladen" dialog. If that second fetch fails too,
# the app still starts and shows the dialog.
try:
    import pyarrow  # noqa: F401
except ImportError:
    pass

TABLES: list[str] = [
    "stops_sample", "agg_station_month_type", "agg_station_hour_type", "agg_major_hour_weekday_type",
    "agg_hour_weekday_type", "agg_daily_type", "agg_line_route", "agg_line_kpi", "agg_station_kpi",
    "agg_stretch", "stations", "data_quality", "dq_daily", "collector_runs",
]
CATEGORIES = ["Fernverkehr", "Regionalverkehr", "S-Bahn", "Bus/SEV"]
DELAY_THRESHOLD = 6  # minutes; a stop counts as "verspätet" from here on
MIN_VALID = 20  # ratios from fewer valid stops are not shown as results
WEEKDAY_LABELS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONTH_NAMES = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
               "September", "Oktober", "November", "Dezember"]
MEASURES = ["n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"]


def is_browser() -> bool:
    return sys.platform == "emscripten"


def processed_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "processed"


def base_url() -> str:
    """Site root in the browser: everything before /shinylive/ in the worker's URL."""
    import js  # only available in Pyodide

    return str(js.location.href).split("/shinylive/")[0]


def read_parquet_bytes(b: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(b))


FETCH_TRIES = 3
RETRY_DELAY_S = 1.0  # grows with each attempt


async def _fetch_bytes(url: str, name: str) -> bytes:
    """The file's bytes via pyfetch, tried up to FETCH_TRIES times.

    GitHub Pages sometimes resets a connection on a cold load; without a retry one lost data file
    would stop the whole app. A 404 is final (the file is missing, trying again does not help).
    """
    import asyncio

    from pyodide.http import pyfetch  # only available in Pyodide

    last: Exception | None = None
    for attempt in range(FETCH_TRIES):
        try:
            r = await pyfetch(url)
            status = r.status
            if status == 200:
                return await r.bytes()
        except Exception as e:  # network errors surface as OSError or JsException
            last, status = e, None
        if status == 404:
            raise RuntimeError(f"Datei {name} nicht gefunden (404)")
        if status is not None:
            last = RuntimeError(f"Datei {name}: HTTP {status}")
        await asyncio.sleep(RETRY_DELAY_S * (attempt + 1))
    raise RuntimeError(f"Die Datei {name} konnte nicht geladen werden.") from last


async def load_bundle(source: Path | None = None) -> dict[str, pd.DataFrame | dict]:
    """All bundle tables plus "manifest". source=None: disk locally, pyfetch in the browser."""
    if source is None and is_browser():
        base = base_url() + "/data/"
        bundle: dict[str, pd.DataFrame | dict] = {}
        for name in TABLES:
            bundle[name] = read_parquet_bytes(await _fetch_bytes(f"{base}{name}.parquet", f"{name}.parquet"))
        bundle["manifest"] = json.loads((await _fetch_bytes(base + "manifest.json", "manifest.json")).decode("utf-8"))
        return bundle
    src = Path(source) if source is not None else processed_dir()
    bundle = {name: pd.read_parquet(src / f"{name}.parquet") for name in TABLES}
    bundle["manifest"] = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    return bundle


def filter_frame(df: pd.DataFrame, months: list[str] | None, categories: list[str] | None) -> pd.DataFrame:
    """Filter on month and train_category, each only if the column exists and the filter is not None."""
    mask = pd.Series(True, index=df.index)
    if months is not None and "month" in df.columns:
        mask &= df["month"].isin(months)
    if categories is not None and "train_category" in df.columns:
        mask &= df["train_category"].isin(categories)
    return df[mask]


def _div(num, den):
    num = pd.to_numeric(num, errors="coerce").astype(float)
    den = pd.to_numeric(den, errors="coerce").astype(float)
    return num / den.where(den != 0)


def add_ratios(df: pd.DataFrame) -> pd.DataFrame:
    """Row-wise mean_delay, share_delayed, share_canceled (NaN when the denominator is 0)."""
    out = df.copy()
    out["mean_delay"] = _div(out["sum_delay"], out["n_valid"])
    out["share_delayed"] = _div(out["n_delayed"], out["n_valid"])
    out["share_canceled"] = _div(out["n_canceled"], out["n_stops"])
    return out


def ratios(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Sum the measure columns per group, then add the ratios."""
    measures = [c for c in MEASURES if c in df.columns]
    return add_ratios(df.groupby(by, as_index=False, observed=True)[measures].sum())


def _safe(num: float, den: float) -> float:
    return num / den if den else math.nan


def kpis(df: pd.DataFrame) -> dict[str, float]:
    """Headline numbers over all rows; NaN where nothing is valid."""
    tot = {c: float(pd.to_numeric(df[c], errors="coerce").sum()) if c in df.columns else 0.0 for c in MEASURES}
    share_delayed = _safe(tot["n_delayed"], tot["n_valid"])
    return {
        "n_stops": tot["n_stops"],
        "n_valid": tot["n_valid"],
        "mean_delay": _safe(tot["sum_delay"], tot["n_valid"]),
        "share_delayed": share_delayed,
        "share_punctual": 1 - share_delayed,
        "share_canceled": _safe(tot["n_canceled"], tot["n_stops"]),
    }


def _bad(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def fmt_pct(x: float) -> str:
    """0.834 -> "83,4 %"; NaN -> "–"."""
    return "–" if _bad(x) else f"{x * 100:.1f} %".replace(".", ",")


def fmt_min(x: float) -> str:
    """3.21 -> "3,2 min"; NaN -> "–"."""
    return "–" if _bad(x) else f"{x:.1f} min".replace(".", ",")


def month_label(m: str) -> str:
    """"2026-03" -> "März 2026"."""
    y, mo = m.split("-")
    return f"{MONTH_NAMES[int(mo) - 1]} {y}"


def period_label(selected: list[str], all_months: list[str]) -> str:
    """The period a figure covers: the whole window, one month, or "k von n Monaten (first bis last)"."""
    sel = sorted(selected)
    span = f"{month_label(sel[0])} bis {month_label(sel[-1])}"
    if set(sel) == set(all_months):
        return span
    if len(sel) == 1:
        return month_label(sel[0])
    return f"{len(sel)} von {len(all_months)} Monaten ({span})"
