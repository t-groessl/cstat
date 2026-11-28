import json
import math

import pandas as pd
from mapdata import MIN_VALID, physical_stations, station_hours, station_points, stations_payload

ST = pd.DataFrame({
    "eva": ["08000001", "08000002", "08000003", "08099999"],
    "station_id": ["8000001", "8000001", "8000003", "08099999"],
    "name": ["Hbf", "Hbf (S)", "Dorf", "Unbekannt"],
    "lat": [50.0, 50.0, 51.0, None], "lon": [8.0, 8.0, 9.0, None],
    "is_major": [True, True, False, False], "n_stops": [900, 100, 10, 50]})
MEAS = dict(n_stops=[60, 40, 10, 50], n_valid=[30, 20, 10, 40], sum_delay=[90, 20, 5, 40], n_delayed=[6, 4, 1, 8], n_canceled=[3, 1, 0, 0])
MT = pd.DataFrame({"eva": ST.eva, "month": "2026-01", "train_category": "Regionalverkehr", **MEAS})


def test_physical_stations_one_row_per_placeable_id():
    ps = physical_stations(ST).set_index("station_id")
    assert list(ps.index) == ["8000001", "8000003"] and ps.loc["8000001", "name"] == "Hbf"
    assert MIN_VALID == 20


def test_points_merge_evas_and_drop_unplaceable():
    p = station_points(ST, MT).set_index("station_id")
    assert list(p.index) == ["8000001", "8000003"]
    assert p.loc["8000001", "n_stops"] == 100 and p.loc["8000001", "name"] == "Hbf"
    assert p.loc["8000001", "mean_delay"] == 110 / 50
    assert math.isnan(p.loc["8000003", "share_delayed"])  # n_valid 10 < MIN_VALID


def test_hours_complete_and_payload_json():
    hrs = pd.DataFrame({"eva": ["08000001"], "hour": [17], "train_category": ["Regionalverkehr"], **{k: [v[0]] for k, v in MEAS.items()}})
    h = station_hours(ST, hrs)
    assert len(h[h.station_id == "8000001"]) == 24
    pl = stations_payload(station_points(ST, MT), h, months_filtered=False)
    assert pl["id"] == ["8000001", "8000003"] and len(pl["h_share"][0]) == 24
    assert pl["h_share"][0][17] == 0.2 and pl["h_share"][0][3] is None and pl["share"][1] is None
    assert pl["h_share"][1] == [None] * 24 and pl["months_filtered"] is False
    json.dumps(pl, allow_nan=False)
