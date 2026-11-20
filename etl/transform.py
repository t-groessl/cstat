"""Per-month transform: one raw monthly file plus its change file -> one interim parquet file.

Every window row of the month gets a ride key, a train category, a label class
(etl.labels) and the delay columns defined in the plan's Global Constraints.
"""
import datetime as dt
from collections.abc import Iterable
from pathlib import Path

import duckdb
import holidays as hol
import pandas as pd

from etl.labels import LABEL_CLASS_SQL, reduce_changes, source_sql

FERNVERKEHR: frozenset[str] = frozenset(
    {"ICE", "IC", "EC", "ECE", "IR", "RJ", "RJX", "NJ", "EN", "TGV", "FLX", "D", "EUR"})
BUS: frozenset[str] = frozenset({"BUS", "SEV", "BSV", "BV", "BVS"})
CATEGORIES = ["Fernverkehr", "Regionalverkehr", "S-Bahn", "Bus/SEV"]

# First full all-station day (notebook 02) and the exclusive end of the window.
WINDOW_START = dt.date(2025, 11, 3)
WINDOW_END = dt.date(2026, 11, 1)

STATE_CODES: dict[str, str] = {
    "BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen",
    "HH": "Hamburg", "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen",
    "NW": "Nordrhein-Westfalen", "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen",
    "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein", "TH": "Thüringen",
}

MEMORY_LIMIT = "20GB"


def _in(values: Iterable[str]) -> str:
    return ", ".join(f"'{v}'" for v in sorted(values))


def category_sql(col: str = "train_type") -> str:
    """DuckDB CASE mapping a train type to one of CATEGORIES (NULL stays NULL)."""
    return f"""case when {col} is null then null
        when upper({col}) in ({_in(FERNVERKEHR)}) then 'Fernverkehr'
        when upper({col}) = 'S' or regexp_matches(upper({col}), '^S[0-9]+$') then 'S-Bahn'
        when upper({col}) in ({_in(BUS)}) then 'Bus/SEV'
        else 'Regionalverkehr' end"""


def holiday_dates(years: Iterable[int]) -> list[dt.date]:
    """Nationwide German public holidays."""
    return sorted(hol.country_holidays("DE", years=list(years)))


def holiday_table(years: Iterable[int]) -> pd.DataFrame:
    """One row per (date, federal_state) holiday, nationwide ones included."""
    years = list(years)
    rows = [(d, state) for code, state in STATE_CODES.items()
            for d in hol.country_holidays("DE", subdiv=code, years=years)]
    return pd.DataFrame(rows, columns=["date", "federal_state"]).sort_values(["date", "federal_state"],
                                                                              ignore_index=True)


def connect(tmp_dir: Path) -> duckdb.DuckDBPyConnection:
    """Connection setup of notebook 03 cell 1, for the real months."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(f"SET memory_limit = '{MEMORY_LIMIT}'")
    con.execute(f"SET temp_directory = '{tmp_dir.as_posix()}'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("LOAD icu")
    return con


def build_interim(raw_path: Path, change_path: Path, out_path: Path, month: str,
                  holidays: list[dt.date]) -> int:
    """Write the interim file of one month and return the number of rows written."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    con = connect(out_path.parent / "tmp")
    try:
        reduce_changes(con, change_path, "per_id")
        con.register("holiday_df", pd.DataFrame({"date": pd.to_datetime(pd.Series(holidays, dtype=object))}))
        con.execute("create temp table hol as select distinct date::date as date from holiday_df")
        sql = f"""
        with p as (
            select *,
                train_line_ride_id || '-' || split_part(id, '-', -2) as ride_key,
                {category_sql()} as train_category,
                arrival_is_canceled or departure_is_canceled as canceled,
                coalesce(arrival_planned_time, departure_planned_time, time) as plan_ts
            from read_parquet('{Path(raw_path).as_posix()}')),
        w as (
            select * from p
            where strftime(plan_ts, '%Y-%m') = '{month}'
              and plan_ts >= '{WINDOW_START}' and plan_ts < '{WINDOW_END}'),
        j as (
            select w.*, f.chosen_snap, f.chosen_act, f.chosen_dct,
                case when not canceled and arrival_planned_time is not null
                     then datediff('minute', arrival_planned_time, arrival_change_time) end as arr_diff,
                case when not canceled and departure_planned_time is not null
                     then datediff('minute', departure_planned_time, departure_change_time) end as dep_diff
            from w left join per_id f using (id)),
        k as (
            select *, {source_sql('arrival')} as arr_src, {source_sql('departure')} as dep_src,
                sum(canceled::int) over (partition by ride_key) as ride_canc,
                count(*) over (partition by ride_key) as ride_n
            from j),
        c as (
            select *, {LABEL_CLASS_SQL} as label_class from k),
        d as (
            select *,
                case when label_class in ('K', 'T6', 'T7') then arr_diff end::smallint as arr_delay,
                case when dep_src = 'A' and not canceled and train_category is distinct from 'Bus/SEV'
                     then dep_diff end::smallint as dep_delay
            from c),
        l as (
            select *,
                case when train_line_station_num < 100
                      and lag(train_line_station_num) over r = train_line_station_num - 1
                     then lag(dep_delay) over r end as prev_dep_delay
            from d
            window r as (partition by ride_key, train_line_station_num >= 100 order by train_line_station_num))
        select
            l.id, eva, station_name, train_type, train_category,
            train_type || ' ' || coalesce(line_number, train_number) || ' -> '
                || coalesce(final_destination_station, '?') as line_key,
            train_line_ride_id as ride_id, ride_key,
            train_line_station_num::smallint as route_pos,
            time, plan_ts as planned_ts, plan_ts::date as date, '{month}' as month,
            hour(plan_ts)::tinyint as hour, isodow(plan_ts)::tinyint as weekday,
            hol.date is not null as is_holiday_national,
            label_class, arr_delay, dep_delay, arr_delay >= 6 as delayed, canceled,
            prev_dep_delay::smallint as prev_dep_delay,
            is_replacement_train as is_replacement, is_additional_stop as is_additional, has_plan_record
        from l left join hol on hol.date = l.plan_ts::date
        """
        con.execute(f"copy ({sql}) to '{out_path.as_posix()}' (format parquet, compression zstd)")
        return con.sql(f"select count(*) from '{out_path.as_posix()}'").fetchone()[0]
    finally:
        con.close()
