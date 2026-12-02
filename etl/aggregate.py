"""Bundle tables from the interim files (one function per table of the plan's Bundle schema).

Every table stores counts and sums only (MEASURES_SQL); ratios are computed in the app,
so the app can re-aggregate under any month/category filter.
"""
import calendar
import datetime as dt

import duckdb
import pandas as pd

from etl.transform import WINDOW_START

MEASURES_SQL = ("count(*) as n_stops, count(arr_delay) as n_valid, coalesce(sum(arr_delay), 0)::bigint as sum_delay, "
                "count_if(delayed)::bigint as n_delayed, count_if(canceled)::bigint as n_canceled")
QUANTILES_SQL = "quantile_cont(arr_delay, 0.5) as p50_delay, quantile_cont(arr_delay, 0.9) as p90_delay"
ARR_LABEL_CLASSES = "('K', 'T5', 'T6', 'T7', 'R2', 'R3')"


def most_frequent_sql(src: str, keys: str, col: str = "station_name") -> str:
    """SQL for the most frequent non-null `col` per `keys` over `src`; ties go to the alphabetically first.

    Replaces mode(), whose choice among equally frequent values is arbitrary between runs.
    """
    return f"""select {keys}, {col} from (
        select {keys}, {col}, count(*) as c from {src} where {col} is not null group by all)
        qualify row_number() over (partition by {keys} order by c desc, {col}) = 1"""


def register(con: duckdb.DuckDBPyConnection, interim_glob: str, stations: pd.DataFrame,
             holidays_by_state: pd.DataFrame) -> None:
    """Create the views `interim` (all rows), `stops` (without R1, with station and holiday columns), `stations`."""
    con.register("stations", stations)
    con.register("holidays_by_state_df", holidays_by_state)
    con.execute("""create or replace temp table holidays_by_state as
        select distinct cast(date as date) as date, federal_state from holidays_by_state_df""")
    con.execute(f"create or replace view interim as select * from read_parquet('{interim_glob}')")
    con.execute("""
    create or replace view stops as
    select i.*, coalesce(s.is_major, false) as is_major, s.category as station_category, s.federal_state,
           i.is_holiday_national or h.date is not null as is_holiday
    from interim i
    left join stations s using (eva)
    left join holidays_by_state h on h.date = i.date and h.federal_state = s.federal_state
    where i.label_class <> 'R1'
    """)


def _df(con: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    return con.sql(sql).df()


def agg_station_month_type(con) -> pd.DataFrame:
    return _df(con, f"select eva, month, train_category, {MEASURES_SQL} from stops group by all order by all")


def agg_station_hour_type(con) -> pd.DataFrame:
    return _df(con, f"select eva, hour, train_category, {MEASURES_SQL} from stops group by all order by all")


def agg_major_hour_weekday_type(con) -> pd.DataFrame:
    return _df(con, f"""select eva, hour, weekday, train_category, {MEASURES_SQL}
        from stops where is_major group by all order by all""")


def agg_hour_weekday_type(con) -> pd.DataFrame:
    return _df(con, f"select month, hour, weekday, train_category, {MEASURES_SQL} from stops group by all order by all")


def agg_daily_type(con) -> pd.DataFrame:
    return _df(con, f"""select date, month, weekday, is_holiday_national, train_category, {MEASURES_SQL}
        from stops group by all order by all""")


def _lines_sql(min_stops: int) -> str:
    return f"select line_key from stops group by line_key having count(*) >= {int(min_stops)}"


def agg_line_route(con, min_stops: int = 6000) -> pd.DataFrame:
    """Route profile per line and position; additional stops (route_pos >= 100) excluded."""
    keys = "line_key, train_category, route_pos"
    return _df(con, f"""
    with l as (
        select * from stops where route_pos < 100 and line_key in ({_lines_sql(min_stops)})),
    a as (
        select {keys}, count(*) as n_stops, count(arr_delay) as n_valid,
               coalesce(sum(arr_delay), 0)::bigint as sum_delay, count_if(delayed)::bigint as n_delayed,
               {QUANTILES_SQL}
        from l group by {keys}),
    nm as ({most_frequent_sql("l", keys)})
    select a.line_key, a.train_category, a.route_pos, nm.station_name,
           a.n_stops, a.n_valid, a.sum_delay, a.n_delayed, a.p50_delay, a.p90_delay
    from a left join nm using (line_key, train_category, route_pos)
    order by a.line_key, a.route_pos
    """)


def agg_line_kpi(con, min_stops: int = 6000) -> pd.DataFrame:
    """One row per line; delay_gain = mean arr_delay at the last regular position minus at position 2."""
    return _df(con, f"""
    with l as (
        select * from stops where line_key in ({_lines_sql(min_stops)})),
    pos as (
        select line_key, route_pos, avg(arr_delay) as mean_delay, count(arr_delay) as n_valid
        from l where route_pos < 100 group by all),
    last as (
        select line_key, max(route_pos) as last_pos from pos group by line_key),
    gain as (
        select last.line_key, e.mean_delay - s.mean_delay as delay_gain
        from last
        join pos e on e.line_key = last.line_key and e.route_pos = last.last_pos
        join pos s on s.line_key = last.line_key and s.route_pos = 2
        where e.n_valid >= 30 and s.n_valid >= 30)
    select line_key, train_category, count(*) as n_stops, count(arr_delay) as n_valid,
           count(distinct eva) as n_stations, coalesce(sum(arr_delay), 0)::bigint as sum_delay,
           count_if(delayed)::bigint as n_delayed, count_if(canceled)::bigint as n_canceled, {QUANTILES_SQL},
           any_value(gain.delay_gain) as delay_gain
    from l left join gain using (line_key)
    group by line_key, train_category
    order by line_key
    """)


def agg_stretch(con) -> pd.DataFrame:
    """Delay built up between neighbouring regular stops, per unordered station pair, category and month.

    A stretch is two consecutive route positions (< 100) of one ride at different EVAs. The gain is the
    reported arrival delay at the second stop minus the reported departure delay at the first, so it is
    NULL whenever either label is not reported; n_runs counts every run, n_gain only those with a gain.
    """
    return _df(con, """
    with r as (
        select eva, month, train_category, route_pos, arr_delay, prev_dep_delay,
               lag(eva) over w as prev_eva, lag(route_pos) over w as prev_pos
        from stops where route_pos < 100
        window w as (partition by ride_key order by route_pos)),
    p as (
        select least(eva, prev_eva) as eva_a, greatest(eva, prev_eva) as eva_b, train_category, month,
               arr_delay - prev_dep_delay as gain
        from r where prev_pos = route_pos - 1 and prev_eva <> eva)
    select eva_a, eva_b, train_category, month, count(*)::bigint as n_runs, count(gain)::bigint as n_gain,
           coalesce(sum(gain), 0)::bigint as sum_gain
    from p group by all order by all
    """)


def agg_station_kpi(con) -> pd.DataFrame:
    df = _df(con, f"""
    select s.eva, st.name, st.is_major, st.category, {MEASURES_SQL}, {QUANTILES_SQL}
    from stops s join stations st using (eva)
    group by s.eva, st.name, st.is_major, st.category
    order by n_stops desc, s.eva
    """)
    df["category"] = df["category"].astype("Int8")
    return df


def _window_days(month: str) -> int:
    y, m = map(int, month.split("-"))
    first = max(dt.date(y, m, 1), WINDOW_START)
    last = dt.date(y, m, calendar.monthrange(y, m)[1])
    return max((last - first).days + 1, 0)


def data_quality(con, months: list[str]) -> pd.DataFrame:
    """One row per month: coverage, flags and label-quality counts."""
    month_list = ", ".join(f"'{m}'" for m in months)
    df = _df(con, f"""
    with s as (
        select month, count(*) as n_stops, count(distinct eva) as n_stations,
               count_if(canceled)::bigint as n_canceled, count_if(is_replacement)::bigint as n_replacement,
               count_if(is_additional)::bigint as n_additional, count_if(not has_plan_record)::bigint as n_no_plan,
               count_if(arr_delay is null and not canceled)::bigint as n_no_arrival,
               count(*) - count(distinct id) as n_duplicate_ids,
               count_if(label_class in {ARR_LABEL_CLASSES} and train_category <> 'Bus/SEV')::bigint as n_arr_labels,
               count_if(label_class = 'R2')::bigint as n_plan_copy, count_if(label_class = 'T5')::bigint as n_stale
        from stops where month in ({month_list}) group by month),
    i as (
        select month, count_if(label_class = 'R1')::bigint as n_untyped,
               count(distinct date_trunc('hour', time))
                   filter (where strftime(time, '%Y-%m') = month and time >= '{WINDOW_START}') as hours_with_data
        from interim where month in ({month_list}) group by month),
    ph as (
        select month, count(*) as n_planless_hours
        from (select month, date_trunc('hour', planned_ts) as h
              from interim where month in ({month_list})
              group by all having count_if(not has_plan_record) > count(*) / 2)
        group by month)
    select s.month, n_stops, n_stations, hours_with_data, n_canceled, n_replacement, n_additional,
           n_no_plan, n_no_arrival, n_duplicate_ids, coalesce(n_planless_hours, 0) as n_planless_hours,
           n_untyped, n_arr_labels, n_plan_copy, n_stale
    from s join i using (month) left join ph using (month)
    order by s.month
    """)
    df.insert(4, "hours_expected", [_window_days(m) * 24 for m in df["month"]])
    return df


def dq_daily(con) -> pd.DataFrame:
    """Per day: rail stops with an arrival label, plan copies (R2) and stale forecasts (T5)."""
    return _df(con, f"""
    select date, count_if(label_class in {ARR_LABEL_CLASSES})::bigint as n_arr_labels,
           count_if(label_class = 'R2')::bigint as n_plan_copy, count_if(label_class = 'T5')::bigint as n_stale
    from stops where train_category <> 'Bus/SEV'
    group by date order by date
    """)


SAMPLE_COLUMNS = ("id, eva, station_name, train_type, train_category, line_key, route_pos, month, date, hour, "
                  "weekday, is_holiday, arr_delay, dep_delay, delayed, canceled, label_class, prev_dep_delay, "
                  "is_major, station_category")


def stops_sample(con, months: list[str], per_month: int = 50000) -> pd.DataFrame:
    """Deterministic sample: per month the per_month stops with the smallest hash(id)."""
    parts = [_df(con, f"""select {SAMPLE_COLUMNS} from stops where month = '{m}'
                          order by hash(id), id limit {int(per_month)}""") for m in months]
    df = pd.concat(parts, ignore_index=True)
    for col in ("arr_delay", "dep_delay", "prev_dep_delay"):
        df[col] = df[col].astype("Int16")
    df["station_category"] = df["station_category"].astype("Int8")
    df["delayed"] = df["delayed"].astype("boolean")
    return df
