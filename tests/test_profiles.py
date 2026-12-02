import pandas as pd
from profiles import line_route, line_table, station_choices, station_hour_profile, station_ranking, station_rows

STATIONS = pd.DataFrame({
    "eva": ["1", "2", "3", "4"], "station_id": ["H", "H", "K", "X"],
    "name": ["Hamburg Hbf", "Hamburg Hbf", "Kleinstadt", None], "n_stops": [500, 300, 900, 50],
    "is_major": [True, True, False, False], "lat": [53.5, 53.5, 50.0, None]})


def _measures(**kw):
    base = {"n_stops": 0, "n_valid": 0, "sum_delay": 0, "n_delayed": 0, "n_canceled": 0}
    return {**base, **kw}


def test_choices_put_large_stations_first_and_keep_stations_without_coordinates():
    assert station_choices(STATIONS) == {"H": "Hamburg Hbf", "K": "Kleinstadt", "X": "EVA 4"}


def test_ranking_pools_evas_and_applies_min_stops():
    mt = pd.DataFrame([{"eva": "1", **_measures(n_stops=60, n_valid=50, sum_delay=100, n_delayed=10)},
                       {"eva": "2", **_measures(n_stops=40, n_valid=30, sum_delay=60, n_delayed=6)},
                       {"eva": "3", **_measures(n_stops=30, n_valid=10, sum_delay=20, n_delayed=1)}])
    r = station_ranking(STATIONS, mt, min_stops=25)
    assert list(r["Bahnhof"]) == ["Hamburg Hbf", "Kleinstadt"]
    assert r.loc[0, "Halte"] == 100 and r.loc[0, "Ø Verspätung (min)"] == 2.0 and r.loc[0, "Anteil verspätet (%)"] == 20.0
    assert pd.isna(r.loc[1, "Anteil verspätet (%)"])  # 10 valid stops < MIN_VALID
    assert station_ranking(STATIONS, mt, min_stops=200).empty


def test_station_rows_and_hour_profile_sum_all_evas():
    ht = pd.DataFrame([{"eva": "1", "hour": 7, **_measures(n_stops=5, n_valid=5, n_delayed=1)},
                       {"eva": "2", "hour": 7, **_measures(n_stops=3, n_valid=3, n_delayed=1)},
                       {"eva": "3", "hour": 7, **_measures(n_stops=9, n_valid=9)}])
    p = station_hour_profile(STATIONS, ht, "H")
    assert len(p) == 24 and p.loc[7, "n_valid"] == 8 and p.loc[7, "share_delayed"] == 0.25 and p.loc[0, "n_stops"] == 0
    assert station_rows(STATIONS, ht, "nope", ["hour"]).empty


def test_line_route_blanks_thin_positions():
    r = pd.DataFrame({"line_key": ["L"] * 3, "route_pos": [3, 1, 2], "station_name": list("CAB"),
                      **{k: [100, 100, 100] for k in ["n_stops"]}, "n_valid": [100, 0, 5],
                      "sum_delay": [300, 0, 10], "n_delayed": [10, 0, 1], "p50_delay": [2.0, None, 1.0],
                      "p90_delay": [6.0, None, 3.0]})
    d = line_route(r, "L")
    assert list(d["route_pos"]) == [1, 2, 3] and d["mean_delay"].isna().tolist() == [True, True, False]


def test_line_table_takes_top_lines_and_drops_incomplete_ones():
    k = pd.DataFrame({"line_key": ["a", "b", "c", "bus"], "n_stops": [300, 200, 100, 400],
                      "n_valid": [250, 150, 80, 0], "sum_delay": [500, 300, 80, 0], "n_delayed": [25, 15, 4, 0],
                      "n_canceled": [3, 2, 1, 5], "p50_delay": [1.0, 1.0, 0.0, None],
                      "p90_delay": [6.0, 5.0, 3.0, None], "delay_gain": [2.0, None, 0.5, None]})
    lines, dropped = line_table(k, top=3)
    assert list(lines["line_key"]) == ["a"] and dropped == 2  # bus: no valid stops, b: no delay_gain
