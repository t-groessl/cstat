"""Label quality per stop: a port of notebook 03 §2–3 (cells 5 and 9).

The dataset release keeps, per stop id, the newest change snapshot that carries
change information. If that snapshot has no time, the planned time is copied in
and the delay reads 0 (plan copy). If the snapshot was taken before the time it
reports, the delay is a stale DB forecast. This module rebuilds that choice from
the change files so every stop can be classified.

Snapshot times are UTC; plan and change times are naive Berlin local time.
All SQL here needs the DuckDB `icu` extension (`LOAD icu`).
"""
from pathlib import Path

import duckdb
import pandas as pd

# Notebook 03 cell 9, verbatim: a snapshot "carries change information".
PASSES_SQL = """(arrival_change_time is not null or departure_change_time is not null
   or arrival_cancellation_time is not null or departure_cancellation_time is not null
   or arrival_planned_status = 'a' or departure_planned_status = 'a'
   or arrival_change_status is not null or departure_change_status is not null
   or train_label_type = 'e' or replaced_train_type is not null or replaced_train_number is not null
   or replaced_train_label_type is not null or replaced_train_owner is not null
   or replaced_train_filter_flags is not null)"""

SNAP_BERLIN_SQL = "timezone('Europe/Berlin', timezone('UTC', snapshot_timestamp))"


def reduce_changes(con: duckdb.DuckDBPyConnection, change_path: Path, table: str = "per_id") -> None:
    """Create temp table `table` with one row per id: chosen_snap, chosen_act, chosen_dct."""
    con.execute(f"""
    create or replace temp table {table} as
    with s as (
        select id, {SNAP_BERLIN_SQL} as snap,
               arrival_change_time as act, departure_change_time as dct, {PASSES_SQL} as passes
        from read_parquet('{Path(change_path).as_posix()}'))
    select id,
        max(snap) filter (where passes) as chosen_snap,
        arg_max_null(act, snap) filter (where passes) as chosen_act,
        arg_max_null(dct, snap) filter (where passes) as chosen_dct
    from s group by id
    """)


def source_sql(kind: str) -> str:
    """Label source of the arrival or departure time: 'A' reported, 'B' stale forecast, 'C' plan copy.

    NULL when the stop is cancelled or has no planned time of that kind. Needs the
    columns canceled, <kind>_planned_time, <kind>_change_time, chosen_snap and chosen_act/chosen_dct.
    'C' merges the notebook's C1 (never in the feed) and C2 (newest snapshot without a time).
    """
    short = {"arrival": "act", "departure": "dct"}[kind]
    return f"""case when canceled or {kind}_planned_time is null then null
        when chosen_snap is null then 'C'
        when chosen_{short} is null then 'C'
        when chosen_snap >= {kind}_change_time then 'A'
        else 'B' end"""


# Notebook 03 cell 9, with short codes. First match wins. Needs the columns train_type,
# train_category, canceled, ride_canc, ride_n, arrival_planned_time, arr_src and arr_diff
# (the raw arrival delay in minutes, NULL when cancelled or without planned arrival).
LABEL_CLASS_SQL = """case
    when train_type is null then 'R1'
    when train_category = 'Bus/SEV' then 'T1'
    when canceled and ride_canc = ride_n then 'T2'
    when canceled then 'T3'
    when arrival_planned_time is null then 'T4'
    when arr_src = 'C' then 'R2'
    when arr_src = 'B' then 'T5'
    when arr_diff < -60 then 'R3'
    when arr_diff < -10 then 'T6'
    when arr_diff > 180 then 'T7'
    else 'K' end"""


def collector_runs(change_paths: list[Path]) -> pd.DataFrame:
    """Collector runs (notebook 03 cell 5): clusters of snapshot times with no pause over 30 min.

    Columns run_start, run_end (Berlin local), n_requests (distinct snapshot times),
    gap_h (hours to the next run start, NULL for the last run).
    """
    files = "[" + ", ".join(f"'{Path(p).as_posix()}'" for p in change_paths) + "]"
    con = duckdb.connect()
    con.execute("LOAD icu")
    return con.sql(f"""
    with snap_times as (
        select distinct {SNAP_BERLIN_SQL} as snap from read_parquet({files})),
    runs as (
        select min(snap) as run_start, max(snap) as run_end, count(*) as n_requests
        from (select snap, sum(new_run) over (order by snap) as run_id
              from (select snap, case when snap - lag(snap) over (order by snap) > interval 30 minute
                                      then 1 else 0 end as new_run
                    from snap_times))
        group by run_id)
    select run_start, run_end, n_requests,
           datediff('minute', run_start, lead(run_start) over (order by run_start)) / 60.0 as gap_h
    from runs order by run_start
    """).df()
