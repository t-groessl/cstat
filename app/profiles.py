"""Data for the Bahnhöfe & Linien tab: station picker, ranking, one station's profiles, lines.

Pure pandas (no Shiny), so it is tested directly. Stations are physical stations (station_id):
all EVAs of one station are pooled, as on the map. Unlike the map, stations without
coordinates are kept, since nothing here has to be placed.
"""
import pandas as pd

from loader import MEASURES, MIN_VALID, _div, add_ratios
from mapdata import _pool, _ratios

RANKING_COLUMNS = {"name": "Bahnhof", "n_stops": "Halte", "mean_delay": "Ø Verspätung (min)",
                   "share_delayed": "Anteil verspätet (%)", "share_canceled": "Ausfälle (%)"}
LINE_DIMENSIONS = ["n_stops", "mean_delay", "p50_delay", "p90_delay", "share_delayed", "share_canceled", "delay_gain"]


def station_names(stations: pd.DataFrame) -> pd.DataFrame:
    """One row per station_id: name (of its EVA with most stops, else "EVA <eva>"), is_major, n_stops (summed)."""
    s = stations.sort_values(["n_stops", "eva"], ascending=[False, True])
    out = s.groupby("station_id", sort=False).agg(
        name=("name", "first"), eva=("eva", "first"), is_major=("is_major", "any"), n_stops=("n_stops", "sum"))
    out["name"] = out["name"].fillna("EVA " + out["eva"])
    out = out.reset_index().sort_values(["is_major", "n_stops", "station_id"], ascending=[False, False, True])
    return out[["station_id", "name", "is_major", "n_stops"]].reset_index(drop=True)


def station_choices(stations: pd.DataFrame) -> dict[str, str]:
    """{station_id: name} for the picker, large stations first, then by stops."""
    names = station_names(stations)
    return dict(zip(names["station_id"], names["name"]))


def station_ranking(stations: pd.DataFrame, month_type: pd.DataFrame, min_stops: int) -> pd.DataFrame:
    """Stations with at least min_stops stops in an already filtered agg_station_month_type, most stops first.

    German column names; percentages as numbers (so the grid sorts and filters them); ratios from
    fewer than MIN_VALID stops stay empty.
    """
    pooled = _ratios(_pool(stations, month_type, []))
    pooled = pooled[pooled["n_stops"] >= max(min_stops, 1)]
    out = pooled.merge(station_names(stations)[["station_id", "name"]], on="station_id", how="left")
    out = out.sort_values(["n_stops", "station_id"], ascending=[False, True])
    out["mean_delay"] = out["mean_delay"].round(1)
    for col in ("share_delayed", "share_canceled"):
        out[col] = (out[col] * 100).round(1)
    return out[list(RANKING_COLUMNS)].rename(columns=RANKING_COLUMNS).reset_index(drop=True)


def station_rows(stations: pd.DataFrame, df: pd.DataFrame, station_id: str, by: list[str]) -> pd.DataFrame:
    """Measures of one physical station per `by` (all its EVAs summed), with ratios."""
    evas = stations.loc[stations["station_id"] == station_id, "eva"]
    part = df[df["eva"].isin(evas)]
    if part.empty:
        return part.assign(**{c: pd.Series(dtype=float) for c in ("mean_delay", "share_delayed", "share_canceled")})
    return add_ratios(part.groupby(by, as_index=False, observed=True)[[c for c in MEASURES if c in part]].sum())


def station_hour_profile(stations: pd.DataFrame, hour_type: pd.DataFrame, station_id: str) -> pd.DataFrame:
    """Hours 0-23 (complete, empty hours with zero stops) of one station."""
    rows = station_rows(stations, hour_type, station_id, ["hour"])
    grid = pd.DataFrame({"hour": range(24)})
    full = grid.merge(rows[["hour", *[c for c in MEASURES if c in rows]]], on="hour", how="left")
    full[[c for c in MEASURES if c in full]] = full[[c for c in MEASURES if c in full]].fillna(0).astype("int64")
    return add_ratios(full)


def line_choices(line_kpi: pd.DataFrame) -> dict[str, str]:
    """{line_key: label} of an already filtered agg_line_kpi, most stops first."""
    d = line_kpi.sort_values(["n_stops", "line_key"], ascending=[False, True])
    return {k: f"{k} ({n:,} Halte)".replace(",", ".") for k, n in zip(d["line_key"], d["n_stops"])}


def line_route(line_route_table: pd.DataFrame, line_key: str) -> pd.DataFrame:
    """Positions of one line with ratios; values from fewer than MIN_VALID valid stops are blanked."""
    d = line_route_table[line_route_table["line_key"] == line_key].sort_values("route_pos").copy()
    d["mean_delay"] = _div(d["sum_delay"], d["n_valid"])  # the route table has no n_canceled, so no add_ratios
    d["share_delayed"] = _div(d["n_delayed"], d["n_valid"])
    thin = d["n_valid"] < MIN_VALID
    d.loc[thin, ["mean_delay", "p50_delay", "p90_delay", "share_delayed"]] = float("nan")
    return d.reset_index(drop=True)


def line_table(line_kpi: pd.DataFrame, top: int) -> tuple[pd.DataFrame, int]:
    """The `top` lines by stops of an already filtered agg_line_kpi, with ratios; lines missing a value are
    dropped (parallel coordinates cannot draw gaps). Returns (lines, number dropped)."""
    d = add_ratios(line_kpi.sort_values(["n_stops", "line_key"], ascending=[False, True]).head(top))
    d = d[d["n_valid"] >= MIN_VALID]
    complete = d[LINE_DIMENSIONS].notna().all(axis=1)
    return d[complete].reset_index(drop=True), int((~complete).sum()) + (min(top, len(line_kpi)) - len(d))
