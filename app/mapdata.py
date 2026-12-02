"""Map payloads: physical stations, their measures, and the JSON sent to app/www/map.js.

Pure pandas (no Shiny), so it is tested directly. Bundle tables are keyed by EVA; the map
shows one point per station_id (all EVAs of a physical station pooled). Ratios from fewer
than MIN_VALID stops are set to NaN (None in the payload) and drawn grey by the map.

Three messages: `map-stations` (whole-day values, ~0.5 MB, on every month or category change),
`map-hours` (24 values per station, ~3 MB, only on category change, since the hourly
table ignores the month filter) and `map-stretches` (delay built up between neighbouring
stations, on every month or category change).
"""
import math

import numpy as np
import pandas as pd

from charts import DELAY_SCALE, NO_DATA_COLOR
from loader import MEASURES, MIN_VALID

# Fixed colour stops on DELAY_SCALE per measure, so slider frames and filters stay comparable.
MAP_STOPS: dict[str, list[float]] = {
    "share": [0.05, 0.12, 0.2, 0.3, 0.45],
    "mean": [1, 2.5, 4, 6, 9],
    "canc": [0.01, 0.03, 0.05, 0.08, 0.15],
}

MIN_GAIN = 30  # a stretch is drawn only with at least this many runs with a reported gain
GAIN_STOPS = [-1.5, -0.3, 0, 1.2, 3]  # minutes gained per run, on GAIN_SCALE (blue: made up, red: built up)


def physical_stations(stations: pd.DataFrame) -> pd.DataFrame:
    """One row per station_id with coordinates: name of its EVA with most stops, lat, lon, is_major (any)."""
    s = stations[stations["lat"].notna() & stations["lon"].notna()]
    s = s.sort_values(["n_stops", "eva"], ascending=[False, True])
    out = s.groupby("station_id", sort=False).agg(
        name=("name", "first"), lat=("lat", "first"), lon=("lon", "first"), is_major=("is_major", "any"))
    return out.reset_index()


def _ratios(df: pd.DataFrame) -> pd.DataFrame:
    """mean_delay, share_delayed (n_valid >= MIN_VALID) and share_canceled (n_stops >= MIN_VALID), else NaN."""
    valid = df["n_valid"].astype(float).where(df["n_valid"] >= MIN_VALID)
    stops = df["n_stops"].astype(float).where(df["n_stops"] >= MIN_VALID)
    df["mean_delay"] = df["sum_delay"] / valid
    df["share_delayed"] = df["n_delayed"] / valid
    df["share_canceled"] = df["n_canceled"] / stops
    return df


def _pool(stations: pd.DataFrame, df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Sum the measures of all EVAs of a station_id (plus any extra keys in `by`)."""
    m = df.merge(stations[["eva", "station_id"]], on="eva", how="inner")
    return m.groupby(["station_id", *by], as_index=False)[MEASURES].sum()


def station_points(stations: pd.DataFrame, month_type: pd.DataFrame) -> pd.DataFrame:
    """Placeable stations with pooled measures and ratios over an already filtered agg_station_month_type."""
    pooled = _pool(stations, month_type, [])
    out = physical_stations(stations).merge(pooled, on="station_id", how="inner")
    out = out[out["n_stops"] > 0].sort_values(["n_stops", "station_id"], ascending=[False, True])
    return _ratios(out.reset_index(drop=True))


def station_hours(stations: pd.DataFrame, hour_type: pd.DataFrame) -> pd.DataFrame:
    """station_id x hour 0-23 (complete) over an already filtered agg_station_hour_type, summed over categories."""
    pooled = _pool(stations, hour_type, ["hour"])
    ids = pooled["station_id"].unique()
    grid = pd.MultiIndex.from_product([ids, range(24)], names=["station_id", "hour"])
    full = pooled.set_index(["station_id", "hour"]).reindex(grid, fill_value=0).reset_index()
    return _ratios(full)


def _clean(values, digits: int) -> list:
    """Floats rounded, NaN -> None (json.dumps-able, no NaN tokens)."""
    return [None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), digits)
            for v in values]


def _hourly(hours: pd.DataFrame, ids: list[str], col: str, digits: int | None) -> list[list]:
    """One 24-value list per id; floats rounded to `digits` (None: integer counts), NaN -> None."""
    wide = hours.pivot(index="station_id", columns="hour", values=col).reindex(index=ids, columns=range(24))
    rows = wide.to_numpy(dtype=float)
    if digits is None:
        return [[None if np.isnan(v) else int(v) for v in row] for row in rows]
    return [_clean(row, digits) for row in rows]


def stations_payload(points: pd.DataFrame, months_filtered: bool) -> dict:
    """The `map-stations` message: per-station lists in `points` order (whole-day values)."""
    return {
        "id": points["station_id"].tolist(),
        "name": points["name"].tolist(),
        "lon": _clean(points["lon"], 5),
        "lat": _clean(points["lat"], 5),
        "major": [bool(x) for x in points["is_major"]],
        "n": [int(x) for x in points["n_stops"]],
        "nd": [int(x) for x in points["n_delayed"]],
        "share": _clean(points["share_delayed"], 4),
        "mean": _clean(points["mean_delay"], 2),
        "canc": _clean(points["share_canceled"], 4),
        "months_filtered": bool(months_filtered),
    }


def hours_payload(stations: pd.DataFrame, hours: pd.DataFrame) -> dict:
    """The `map-hours` message: 24 values per placeable station_id that has stops in `hours`."""
    placeable = set(physical_stations(stations)["station_id"])
    ids = sorted(i for i in hours["station_id"].unique() if i in placeable)
    return {
        "id": ids,
        "h_share": _hourly(hours, ids, "share_delayed", 4),
        "h_mean": _hourly(hours, ids, "mean_delay", 2),
        "h_canc": _hourly(hours, ids, "share_canceled", 4),
        "h_n": _hourly(hours, ids, "n_stops", None),
        "h_nd": _hourly(hours, ids, "n_delayed", None),
    }


def _num(x) -> float | None:
    return None if pd.isna(x) else float(x)


def card_data(station_id: str, points: pd.DataFrame, hours: pd.DataFrame) -> dict | None:
    """Figures for the station card; None if the station is not among `points` (unknown or filtered out)."""
    row = points[points["station_id"] == station_id]
    if row.empty:
        return None
    r = row.iloc[0]
    h = hours[hours["station_id"] == station_id].set_index("hour")["share_delayed"].reindex(range(24))
    return {
        "name": r["name"],
        "n_stops": int(r["n_stops"]),
        "is_major": bool(r["is_major"]),
        "share": _num(r["share_delayed"]),
        "mean": _num(r["mean_delay"]),
        "canc": _num(r["share_canceled"]),
        "bars": [_num(v) for v in h],
    }


def share_color(v: float | None) -> str | None:
    """DELAY_SCALE step for a share delayed (binned on MAP_STOPS["share"]); None stays None."""
    if v is None:
        return None
    return DELAY_SCALE[sum(v > s for s in MAP_STOPS["share"][:4])]


def stretch_payload(stations: pd.DataFrame, stretch: pd.DataFrame) -> dict:
    """The `map-stretches` message over an already filtered agg_stretch.

    EVA pairs are pooled per unordered station_id pair; pairs inside one station, pairs without
    coordinates and pooled pairs with n_gain < MIN_GAIN are dropped. gain = sum_gain / n_gain in
    minutes (> 0: delay builds up, < 0: trains make up time). Lines are sorted by n, so the busy
    ones are drawn last, on top.
    """
    keys = ["n_runs", "n_gain", "sum_gain"]
    sid = stations.set_index("eva")["station_id"]
    s = stretch.assign(a=stretch["eva_a"].map(sid), b=stretch["eva_b"].map(sid)).dropna(subset=["a", "b"])
    s = s[s["a"] != s["b"]]
    s = s.assign(id_a=np.minimum(s["a"], s["b"]), id_b=np.maximum(s["a"], s["b"]))
    pooled = s.groupby(["id_a", "id_b"], as_index=False)[keys].sum()
    pooled = pooled[pooled["n_gain"] >= MIN_GAIN]
    xy = physical_stations(stations).set_index("station_id")[["lon", "lat"]]
    pooled = (pooled.join(xy, on="id_a").join(xy.add_prefix("b_"), on="id_b")
              .dropna(subset=["lon", "lat", "b_lon", "b_lat"])
              .sort_values(["n_runs", "id_a", "id_b"]))
    return {
        "a_lon": _clean(pooled["lon"], 5), "a_lat": _clean(pooled["lat"], 5),
        "b_lon": _clean(pooled["b_lon"], 5), "b_lat": _clean(pooled["b_lat"], 5),
        "n": [int(x) for x in pooled["n_runs"]],
        "gain": _clean(pooled["sum_gain"] / pooled["n_gain"], 2),
    }
