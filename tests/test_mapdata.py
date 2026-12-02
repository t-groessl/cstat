import json
import math

import pandas as pd
from mapdata import (MAP_STOPS, MIN_VALID, card_data, hours_payload, physical_stations, share_color,
                     station_hours, station_points, stations_payload)
from charts import DELAY_SCALE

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


def test_hours_complete_and_payloads_json():
    hrs = pd.DataFrame({"eva": ["08000001"], "hour": [17], "train_category": ["Regionalverkehr"], **{k: [v[0]] for k, v in MEAS.items()}})
    h = station_hours(ST, hrs)
    assert len(h[h.station_id == "8000001"]) == 24
    pl = stations_payload(station_points(ST, MT), months_filtered=False)
    assert pl["id"] == ["8000001", "8000003"] and pl["share"][1] is None and pl["months_filtered"] is False
    assert "h_share" not in pl  # hourly values travel in their own message (map-hours)
    hp = hours_payload(ST, h)
    assert hp["id"] == ["8000001"] and len(hp["h_share"][0]) == 24  # only ids with stops in the hour table
    assert hp["h_share"][0][17] == 0.2 and hp["h_share"][0][3] is None
    assert hp["h_n"][0][17] == 60 and hp["h_n"][0][3] == 0 and hp["h_nd"][0][17] == 6
    json.dumps(pl, allow_nan=False)
    json.dumps(hp, allow_nan=False)


def test_empty_selection_gives_empty_payloads():
    none = MT.iloc[0:0]
    p, h = station_points(ST, none), station_hours(ST, none.assign(hour=0))
    assert p.empty and h.empty
    pl, hp = stations_payload(p, months_filtered=True), hours_payload(ST, h)
    assert pl["id"] == [] and pl["months_filtered"] is True and hp["id"] == [] and hp["h_share"] == []
    assert card_data("8000001", p, h) is None


def test_card_data():
    pts, h = station_points(ST, MT), station_hours(ST, MT.assign(hour=8))
    c = card_data("8000001", pts, h)
    assert c["name"] == "Hbf" and c["n_stops"] == 100 and len(c["bars"]) == 24 and c["bars"][8] == 0.2
    assert c["is_major"] is True and c["share"] == 0.2 and c["mean"] == 110 / 50 and c["canc"] == 0.04
    assert c["bars"][0] is None
    assert card_data("nope", pts, h) is None
    assert card_data("8000003", pts, h)["share"] is None  # too few valid stops -> None, not NaN


def test_card_data_none_when_station_filtered_out():
    pts = station_points(ST, MT[MT.eva == "08000003"])
    assert card_data("8000001", pts, station_hours(ST, MT.assign(hour=8))) is None


def test_share_color_bins_on_fixed_stops():
    assert MAP_STOPS["share"] == [0.05, 0.12, 0.2, 0.3, 0.45]
    assert share_color(0.01) == DELAY_SCALE[0] and share_color(0.15) == DELAY_SCALE[2]
    assert share_color(0.9) == DELAY_SCALE[4] and share_color(None) is None


def test_stretch_payload_pools_and_filters():
    from mapdata import MIN_GAIN, stretch_payload
    s = pd.DataFrame({"eva_a": ["08000001", "08000002", "08000001", "08000002"],
                      "eva_b": ["08000003", "08000003", "08000002", "08099999"],
                      "train_category": "Regionalverkehr", "month": "2026-01",
                      "n_runs": [40, 20, 50, 50], "n_gain": [20, 20, 50, 50], "sum_gain": [20, 60, 0, 0]})
    pl = stretch_payload(ST, s)
    assert pl["n"] == [60] and pl["gain"] == [2.0]  # two EVA pairs of one station pair pooled; same-station and unplaceable dropped
    assert stretch_payload(ST, s.assign(n_gain=10))["n"] == []  # pooled n_gain 20 < MIN_GAIN
    assert MIN_GAIN == 30
    assert stretch_payload(ST, s.iloc[:0]) == {k: [] for k in ("a_lon", "a_lat", "b_lon", "b_lat", "n", "gain")}  # nothing selected
