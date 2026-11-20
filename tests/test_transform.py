import datetime as dt
import duckdb
import pandas as pd
from etl.labels import collector_runs
from etl.transform import STATE_CODES, build_interim, category_sql, holiday_dates, holiday_table

def interim(raw_month, raw_change, tmp_path) -> pd.DataFrame:
    out = tmp_path / "stops-2026-01.parquet"
    build_interim(raw_month, raw_change, out, "2026-01", holiday_dates([2026]))
    return duckdb.sql(f"select * from '{out.as_posix()}' order by ride_key, route_pos").df()

def stop(df, ride_key, pos):
    return df[(df.ride_key == ride_key) & (df.route_pos == pos)].iloc[0]

def test_origin_stop_has_null_delay(raw_month, raw_change, tmp_path):
    origin = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 1)
    assert pd.isna(origin.arr_delay) and pd.isna(origin.delayed) and origin.dep_delay == 3 and origin.label_class == "T4"

def test_arrival_delay_and_prev_departure_delay(raw_month, raw_change, tmp_path):
    second = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 2)
    assert second.arr_delay == 10 and second.delayed and second.prev_dep_delay == 3 and second.label_class == "K"
    assert second.hour == 8 and second.weekday == 4 and second.is_holiday_national  # 2026-01-01 is a Thursday

def test_canceled_stop_is_not_punctual(raw_month, raw_change, tmp_path):
    third = stop(interim(raw_month, raw_change, tmp_path), "R1-2601010800", 3)
    assert third.canceled and pd.isna(third.arr_delay) and pd.isna(third.delayed) and third.label_class == "T3"

def test_label_classes_null_unreported_delays(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    copy, stale = stop(df, "R1-2601020800", 2), stop(df, "R1-2601020800", 3)
    assert copy.label_class == "R2" and pd.isna(copy.arr_delay) and pd.isna(copy.dep_delay)
    assert stale.label_class == "T5" and pd.isna(stale.arr_delay)
    assert df.groupby("label_class").size().to_dict() == {"K": 4, "R1": 1, "R2": 1, "R3": 1, "T1": 1, "T3": 1, "T4": 3, "T5": 1}
    bus = df[df.train_category == "Bus/SEV"]
    assert len(bus) == 1 and bus.arr_delay.isna().all() and bus.dep_delay.isna().all()

def test_prev_dep_delay_uses_day_ride_and_reported_departure(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert stop(df, "R1-2601020800", 2).prev_dep_delay == 0      # day 2's own origin, not day 1's 3
    assert pd.isna(stop(df, "R1-2601020800", 3).prev_dep_delay)  # previous departure is a plan copy
    extra = stop(df, "R1-2601010800", 101)
    assert extra.arr_delay == 2 and pd.isna(extra.prev_dep_delay)

def test_window_and_boundary_rows(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert len(df) == 13 and df.train_category.isna().sum() == 1  # rows 14 and 15 dropped, R1 kept
    assert df.planned_ts.between(pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-31 23:59")).all()

def test_category_mapping():
    df = pd.DataFrame({"train_type": ["ICE", "HLB", "S", "s41", "Bus", "SEV", "RE", "ÖBA", None]})
    got = duckdb.sql(f"select {category_sql()} as c from df").df()["c"].tolist()
    assert got[:8] == ["Fernverkehr", "Regionalverkehr", "S-Bahn", "S-Bahn", "Bus/SEV", "Bus/SEV", "Regionalverkehr", "Regionalverkehr"]
    assert pd.isna(got[8])

def test_line_key_and_types(raw_month, raw_change, tmp_path):
    df = interim(raw_month, raw_change, tmp_path)
    assert df.query("ride_id == 'R1'").line_key.iloc[0] == "RE 10 -> Frankfurt (Main) Hbf"
    assert str(df.arr_delay.dtype) in ("Int16", "int16", "float64")  # SMALLINT with NULLs
    assert (df.month == "2026-01").all() and df.eva.str.len().eq(8).all()

def test_holidays_national_and_state():
    assert dt.date(2026, 10, 3) in holiday_dates([2026])
    assert dt.date(2026, 1, 6) not in holiday_dates([2026])  # Heilige Drei Könige is regional
    t = holiday_table([2026])
    assert len(STATE_CODES) == 16 and set(t.federal_state) == set(STATE_CODES.values())
    assert ("2026-01-06", "Bayern") in set(zip(t.date.astype(str), t.federal_state))
    assert ("2026-01-06", "Berlin") not in set(zip(t.date.astype(str), t.federal_state))

def test_collector_runs(raw_change):
    runs = collector_runs([raw_change])
    assert len(runs) == 6 and runs.run_start.iloc[0] == pd.Timestamp("2026-01-01 09:00")  # UTC 08:00 -> Berlin
    assert runs.gap_h.iloc[0] == 23.5 and pd.isna(runs.gap_h.iloc[-1])
