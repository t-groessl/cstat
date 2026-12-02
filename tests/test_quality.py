import pandas as pd
from quality import label_facts, quality_table, unmatched_stations, worst_days


def dq_frame():
    return pd.DataFrame({
        "month": ["2026-03", "2026-10"], "n_stops": [1000, 2000], "n_stations": [10, 11],
        "hours_with_data": [743, 744], "hours_expected": [744, 744], "n_canceled": [30, 40],
        "n_replacement": [5, 6], "n_additional": [1, 2], "n_no_plan": [10, 20], "n_no_arrival": [100, 300],
        "n_duplicate_ids": [0, 0], "n_planless_hours": [10, 1], "n_untyped": [7, 8],
        "n_arr_labels": [800, 1600], "n_plan_copy": [4, 64], "n_stale": [4, 66]})


def test_quality_table_derives_columns():
    t = quality_table(dq_frame())
    assert list(t["Monat"]) == ["Mär\u00a02026", "Okt\u00a02026"]
    assert list(t["Fehlende Stunden"]) == [1, 0]
    assert list(t["Ausfälle (%)"]) == [3.0, 2.0]
    assert t["Ankunft gemeldet (%)"].iloc[1] == round(100 * (1 - 130 / 1600), 1)


def test_worst_days_orders_and_formats():
    daily = pd.DataFrame({"date": pd.to_datetime(["2026-08-27", "2026-08-28", "2026-08-29"]),
                          "n_arr_labels": [100, 100, 0], "n_plan_copy": [10, 20, 0], "n_stale": [5, 10, 0]})
    w = worst_days(daily, 2)
    assert list(w["Tag"]) == ["Fr\u00a028.08.2026", "Do\u00a027.08.2026"]
    assert list(w["Nicht gemeldet (%)"]) == [30.0, 15.0]


def test_label_facts():
    daily = pd.DataFrame({"date": pd.to_datetime(["2026-08-27", "2026-08-28"]), "n_arr_labels": [100, 100],
                          "n_plan_copy": [1, 20], "n_stale": [1, 10]})
    runs = pd.DataFrame({"run_start": pd.to_datetime(["2026-03-01 00:00", "2026-10-01 00:00", "2026-10-01 12:00"]),
                         "gap_h": [6.0, 12.0, float("nan")]})
    f = label_facts(dq_frame(), daily, runs)
    assert f["worst_day"] == "28.08.2026" and abs(f["worst_share"] - 0.3) < 1e-9
    assert f["bad_days"] == 1 and f["n_days"] == 2
    assert f["gaps_over_7h"] == {"2026-03": 0, "2026-10": 1}
    assert f["lowest_month"] == "2026-10" and f["first_below_99"] == "2026-10"
    assert f["gaps_rise"] is None


def test_unmatched_stations():
    stations = pd.DataFrame({"eva": ["1", "2", "3"], "name": ["A", "B", "C"], "n_stops": [50, 10, 940],
                             "matched": [False, False, True]})
    u = unmatched_stations(stations, {"unmatched_stations": {"count": 2, "stops": 60}}, total_stops=1000)
    assert u["count"] == 2 and u["stops"] == 60 and abs(u["share"] - 0.06) < 1e-12
    assert u["largest"] == ["A", "B"]
