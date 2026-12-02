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
    st = build_stations(glob, load_station_index(stations_ndjson))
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
    assert set(ag.agg_daily_type(con).columns) >= {"date", "month", "weekday", "is_holiday_national", "train_category", "n_valid"}
    assert set(ag.agg_station_kpi(con).columns) >= {"eva", "name", "is_major", "category", "p50_delay", "p90_delay"}


def test_measures_are_integers(con):
    for df in (ag.agg_station_month_type(con), ag.agg_line_route(con, min_stops=3), ag.data_quality(con, ["2026-01"])):
        for col in {"n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled", "n_stale"} & set(df.columns):
            assert pd.api.types.is_integer_dtype(df[col]), col


def test_station_hour_type(con):
    df = ag.agg_station_hour_type(con)
    assert set(df.columns) == {"eva", "hour", "train_category", "n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"}
    assert df.n_stops.sum() == 12
    row = df.set_index(["eva", "hour", "train_category"]).loc[("08000284", 8, "Regionalverkehr")]
    assert row.n_stops == 2 and row.n_valid == 1 and row.sum_delay == 10


def test_line_route_name_ties_pick_alphabetically_first():
    c = duckdb.connect()
    c.execute("""create view stops as select * from (values
        ('L1', 'Fernverkehr', 1, 'Zeta', 1, false), ('L1', 'Fernverkehr', 1, 'Alpha', 2, false),
        ('L1', 'Fernverkehr', 2, 'Ypsilon', 0, false), ('L1', 'Fernverkehr', 2, 'Xanten', 0, false),
        ('L1', 'Fernverkehr', 2, 'Ulm', 0, false), ('L1', 'Fernverkehr', 3, 'Mitte', 0, false),
        ('L1', 'Fernverkehr', 3, 'Beta', 0, false), ('L1', 'Fernverkehr', 3, 'Beta', 0, false))
        t(line_key, train_category, route_pos, station_name, arr_delay, delayed)""")
    df = ag.agg_line_route(c, min_stops=1)
    assert df.set_index("route_pos").station_name.to_dict() == {1: "Alpha", 2: "Ulm", 3: "Beta"}

def test_stretch_gain_from_reported_values(con):
    df = ag.agg_stretch(con).set_index(["eva_a", "eva_b"])
    assert len(df) == 2  # additional stop 101 and single-stop rides never form a stretch
    a = df.loc[("08000284", "08089028")]
    assert a.n_runs == 2 and a.n_gain == 1 and a.sum_gain == 7  # day 1: arr 10 at pos 2 − dep 3 at pos 1; day 2 plan copy
    b = df.loc[("08000284", "08099999")]
    assert b.n_runs == 2 and b.n_gain == 0 and b.sum_gain == 0  # cancelled and stale forecast carry no delay
    assert set(df.train_category) == {"Regionalverkehr"} and set(df.month) == {"2026-01"}
