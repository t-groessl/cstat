"""Map payloads: physical stations, their measures, and the JSON sent to app/www/map.js.

Pure pandas (no Shiny), so it is tested directly. Bundle tables are keyed by EVA; the map
shows one point per station_id (all EVAs of a physical station pooled). Ratios from fewer
than MIN_VALID stops are set to NaN (None in the payload) and drawn grey by the map.
"""
import math

import numpy as np
import pandas as pd

from loader import MEASURES

MIN_VALID = 20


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


def _hourly(hours: pd.DataFrame, ids: list[str], col: str, digits: int) -> list[list]:
    wide = hours.pivot(index="station_id", columns="hour", values=col).reindex(index=ids, columns=range(24))
    return [_clean(row, digits) for row in wide.to_numpy(dtype=float)]


def stations_payload(points: pd.DataFrame, hours: pd.DataFrame, months_filtered: bool) -> dict:
    """The `map-stations` message: per-station lists in `points` order plus 24-value hourly lists."""
    ids = points["station_id"].tolist()
    h_n = [[None if np.isnan(v) else int(v) for v in row]
           for row in hours.pivot(index="station_id", columns="hour", values="n_stops")
           .reindex(index=ids, columns=range(24)).to_numpy(dtype=float)]
    return {
        "id": ids,
        "name": points["name"].tolist(),
        "lon": _clean(points["lon"], 5),
        "lat": _clean(points["lat"], 5),
        "major": [bool(x) for x in points["is_major"]],
        "n": [int(x) for x in points["n_stops"]],
        "nd": [int(x) for x in points["n_delayed"]],
        "share": _clean(points["share_delayed"], 4),
        "mean": _clean(points["mean_delay"], 2),
        "canc": _clean(points["share_canceled"], 4),
        "h_share": _hourly(hours, ids, "share_delayed", 4),
        "h_mean": _hourly(hours, ids, "mean_delay", 2),
        "h_canc": _hourly(hours, ids, "share_canceled", 4),
        "h_n": h_n,
        "months_filtered": bool(months_filtered),
    }
