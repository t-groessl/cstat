"""Synthetic raw and change files for month 2026-01 (no real data in tests).

The 15 rows cover every label class of notebook 03; the table in Task 1 of the
implementation plan lists each row with its expected class and delays.
Plan and change times are naive Berlin local time, snapshot times are naive UTC,
exactly like the real files.
"""
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

TS = pa.timestamp("ns")

RAW_SCHEMA = pa.schema([
    ("station_name", pa.string()),
    ("xml_station_name", pa.string()),
    ("eva", pa.string()),
    ("train_number", pa.string()),
    ("line_number", pa.string()),
    ("final_destination_station", pa.string()),
    ("delay_in_min", pa.int32()),
    ("time", TS),
    ("arrival_is_canceled", pa.bool_()),
    ("departure_is_canceled", pa.bool_()),
    ("train_type", pa.string()),
    ("is_additional_stop", pa.bool_()),
    ("is_replacement_train", pa.bool_()),
    ("replaced_train_type", pa.string()),
    ("replaced_train_number", pa.string()),
    ("has_plan_record", pa.bool_()),
    ("train_line_ride_id", pa.string()),
    ("train_line_station_num", pa.int32()),
    ("arrival_planned_time", TS),
    ("arrival_change_time", TS),
    ("departure_planned_time", TS),
    ("departure_change_time", TS),
    ("id", pa.string()),
])  # column order as in the real files

CHANGE_SCHEMA = pa.schema(
    [("id", pa.string()), ("snapshot_timestamp", TS)]
    + [(f"{k}_{c}", TS) for k in ("arrival", "departure") for c in ("change_time", "cancellation_time")]
    + [(f"{k}_{c}", pa.string()) for k in ("arrival", "departure") for c in ("planned_status", "change_status")]
    + [("train_label_type", pa.string())]
    + [(f"replaced_train_{c}", pa.string()) for c in ("type", "number", "label_type", "owner", "filter_flags")]
)

STATION_NAMES = {"08000284": "Nürnberg Hbf", "08089028": "Berlin Ostkreuz", "08099999": "Teststadt"}


def t(day: int, hm: str, month: int = 1, year: int = 2026) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(year, month, day, h, m)


def _diff(planned, change):
    if planned is None or change is None:
        return None
    return int((change - planned).total_seconds() // 60)


def stop(ride, start, pos, eva, train_type, *, arr=None, dep=None, line=None, number="1",
         dest="Frankfurt (Main) Hbf", arr_canc=False, additional=False, plan_record=True,
         time=None, delay=None):
    """One raw row. arr/dep are (planned, change) tuples; start is the ride's first planned time."""
    ap, ac = arr or (None, None)
    dp, dc = dep or (None, None)
    if delay is None:
        delay = _diff(dp, dc) if _diff(dp, dc) is not None else _diff(ap, ac)
    return {
        "station_name": STATION_NAMES[eva], "xml_station_name": STATION_NAMES[eva], "eva": eva,
        "train_number": number, "line_number": line, "final_destination_station": dest,
        "delay_in_min": delay,
        "time": time or dc or ac or dp or ap,
        "arrival_planned_time": ap, "arrival_change_time": ac,
        "departure_planned_time": dp, "departure_change_time": dc,
        "train_type": train_type, "train_line_ride_id": ride, "train_line_station_num": pos,
        "arrival_is_canceled": arr_canc, "departure_is_canceled": False,
        "is_additional_stop": additional, "is_replacement_train": False,
        "replaced_train_type": None, "replaced_train_number": None,
        "id": f"{ride}-{start:%y%m%d%H%M}-{pos}", "has_plan_record": plan_record,
    }


def _rows():
    d1, d2 = t(1, "08:00"), t(2, "08:00")
    r1 = dict(line="10", number="4010")
    rows = [
        # ride R1 on Neujahr: origin, reported, cancelled, additional stop
        (stop("R1", d1, 1, "08089028", "RE", dep=(t(1, "08:00"), t(1, "08:03")), **r1), t(1, "08:00")),
        (stop("R1", d1, 2, "08000284", "RE", arr=(t(1, "08:20"), t(1, "08:30")),
              dep=(t(1, "08:21"), t(1, "08:31")), **r1), t(1, "08:00")),
        (stop("R1", d1, 3, "08099999", "RE", arr=(t(1, "08:40"), t(1, "08:40")), arr_canc=True, delay=0, **r1),
         t(1, "08:00")),
        (stop("R1", d1, 101, "08099999", "RE", arr=(t(1, "08:50"), t(1, "08:52")), additional=True, **r1),
         t(1, "08:00")),
        # same ride id one day later: origin, plan copy, stale forecast
        (stop("R1", d2, 1, "08089028", "RE", dep=(t(2, "08:00"), t(2, "08:00")), **r1), t(2, "07:50")),
        (stop("R1", d2, 2, "08000284", "RE", arr=(t(2, "08:20"), t(2, "08:20")),
              dep=(t(2, "08:21"), t(2, "08:21")), **r1), None),
        (stop("R1", d2, 3, "08099999", "RE", arr=(t(2, "08:40"), t(2, "08:45")), **r1), t(2, "07:30")),
        # single-stop rides
        (stop("ICE123", t(6, "17:05"), 1, "08000284", "ICE", arr=(t(6, "17:05"), t(6, "17:04")), number="123"),
         t(6, "17:00")),
        (stop("HLB1", t(6, "09:00"), 1, "08089028", "HLB", arr=(t(6, "09:00"), t(6, "09:02")), line="RB40"),
         t(6, "09:00")),
        (stop("RE4711", t(10, "12:00"), 1, "08099999", "RE", arr=(t(10, "12:00"), t(10, "10:50")),
              number="4711", dest=None), t(10, "12:00")),
        (stop("S1", t(7, "07:00"), 1, "08089028", "S", dep=(t(7, "07:00"), t(7, "07:01")), line="S3"),
         t(7, "07:00")),
        (stop("BUS1", t(7, "07:00"), 1, "08099999", "Bus", dep=(t(7, "07:00"), t(7, "07:00"))), None),
        (stop("X1", t(8, "12:00"), 1, "08099999", None, plan_record=False, time=t(8, "12:00"), dest=None),
         None),
        # boundary days, planned outside the file month
        (stop("RE9", t(31, "23:50", 12, 2025), 1, "08099999", "RE",
              dep=(t(31, "23:50", 12, 2025), t(31, "23:50", 12, 2025))), None),
        (stop("RE8", t(1, "00:10", 2), 1, "08099999", "RE", dep=(t(1, "00:10", 2), t(1, "00:10", 2))), None),
    ]
    return rows


def _write(rows, schema, path: Path) -> Path:
    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(table, path)
    return path


@pytest.fixture
def raw_month(tmp_path) -> Path:
    """data-2026-01.parquet with the exact raw schema (15 rows)."""
    out = tmp_path / "monthly_processed_data"
    out.mkdir(exist_ok=True)
    return _write([r for r, _ in _rows()], RAW_SCHEMA, out / "data-2026-01.parquet")


@pytest.fixture
def raw_change(tmp_path) -> Path:
    """Change snapshots for 2026-01 (UTC snapshot times, 6 collector runs)."""
    snaps = []
    for r, snap in _rows():
        if snap is None:
            continue
        rec = dict.fromkeys(CHANGE_SCHEMA.names)
        rec.update(id=r["id"], snapshot_timestamp=snap,
                   arrival_change_time=r["arrival_change_time"],
                   departure_change_time=r["departure_change_time"])
        snaps.append(rec)
    out = tmp_path / "monthly_processed_data_change"
    out.mkdir(exist_ok=True)
    return _write(snaps, CHANGE_SCHEMA, out / "data-2026-01.parquet")


@pytest.fixture
def stations_ndjson(tmp_path) -> Path:
    """Two db-stations records: Ostkreuz (eva 08089028 only via additionalIds) and Nürnberg Hbf."""
    path = tmp_path / "db-stations-full.ndjson"
    path.write_text(
        '{"id":"8011162","additionalIds":["8089028"],"name":"Ostkreuz",'
        '"location":{"latitude":52.503037,"longitude":13.469105},"category":2,"federalState":"Berlin"}\n'
        '{"id":"8000284","additionalIds":[],"name":"Nürnberg Hbf",'
        '"location":{"latitude":49.4456,"longitude":11.0823},"category":1,"federalState":"Bayern"}\n',
        encoding="utf-8")
    return path


@pytest.fixture
def bundle_dir(tmp_path, raw_month, raw_change, stations_ndjson) -> Path:
    """The Task 2-5 pipeline on the fixtures, written as a bundle (min_stops=3, per_month=5)."""
    import duckdb

    from etl import aggregate as ag
    from etl.build import assemble_tables, write_bundle, write_manifest
    from etl.stations import build_stations, load_station_index
    from etl.transform import build_interim, holiday_dates, holiday_table

    interim_dir = tmp_path / "interim"
    build_interim(raw_month, raw_change, interim_dir / "stops-2026-01.parquet", "2026-01", holiday_dates([2026]))
    glob = (interim_dir / "stops-*.parquet").as_posix()
    stations = build_stations(glob, load_station_index(stations_ndjson))
    con = duckdb.connect()
    ag.register(con, glob, stations, holiday_table([2026]))
    tables = assemble_tables(con, stations, ["2026-01"], [raw_change], per_month=5, min_stops=3)
    out = tmp_path / "processed"
    sizes = write_bundle(tables, out)
    write_manifest(out, ["2026-01"], 15, sizes, {k: len(v) for k, v in tables.items()}, {"count": 1, "stops": 4})
    return out


@pytest.fixture
def tiny_ratios() -> pd.DataFrame:
    """Ratio frame for the Zeitmuster charts: 8 distinct (hour, weekday) pairs, 2 categories, months and dates."""
    df = pd.DataFrame({
        "hour": [6, 7, 8, 9, 16, 17, 18, 19],
        "weekday": [1, 2, 3, 4, 5, 6, 7, 1],
        "train_category": ["Fernverkehr", "S-Bahn"] * 4,
        "month": ["2025-12"] * 4 + ["2026-01"] * 4,
        "date": pd.to_datetime(["2025-12-25"] * 4 + ["2026-01-02"] * 4),
        "is_holiday_national": [True] * 4 + [False] * 4,
        "n_stops": 120, "n_valid": 100, "sum_delay": range(100, 900, 100),
        "n_delayed": range(5, 45, 5), "n_canceled": 6})
    df["mean_delay"] = df.sum_delay / df.n_valid
    df["share_delayed"] = df.n_delayed / df.n_valid
    df["share_canceled"] = df.n_canceled / df.n_stops
    return df
