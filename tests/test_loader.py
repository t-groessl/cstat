import asyncio
import math
import pandas as pd
from loader import TABLES, add_ratios, filter_frame, fmt_pct, kpis, load_bundle, month_label, period_label, ratios

def test_load_bundle_from_disk(bundle_dir):
    b = asyncio.run(load_bundle(source=bundle_dir))
    assert set(b) == set(TABLES) | {"manifest"}
    assert b["manifest"]["months"] == ["2026-01"] and len(b["stations"]) == 3

def test_filter_frame_ignores_missing_columns():
    df = pd.DataFrame({"month": ["2025-11", "2025-12"], "n_valid": [1, 2]})
    assert filter_frame(df, ["2025-12"], ["Fernverkehr"]).n_valid.tolist() == [2]

def test_ratios_and_kpis():
    df = pd.DataFrame({"g": ["a", "a", "b"], "n_stops": [2, 2, 1], "n_valid": [2, 2, 0], "sum_delay": [4, 8, 0], "n_delayed": [1, 1, 0], "n_canceled": [0, 1, 1], "p50_delay": [1, 2, 3]})
    r = ratios(df, ["g"]).set_index("g")
    assert r.loc["a", "mean_delay"] == 3 and r.loc["a", "share_delayed"] == 0.5 and math.isnan(r.loc["b", "mean_delay"])
    assert add_ratios(df).mean_delay.tolist()[:2] == [2.0, 4.0] and "p50_delay" in add_ratios(df).columns
    assert kpis(df)["share_punctual"] == 0.5

def test_kpis_on_empty_frame():
    k = kpis(pd.DataFrame(columns=["n_stops", "n_valid", "sum_delay", "n_delayed", "n_canceled"]))
    assert k["n_stops"] == 0 and math.isnan(k["mean_delay"]) and fmt_pct(k["share_delayed"]) == "–"


def test_month_and_period_labels():
    months = ["2025-11", "2025-12", "2026-01"]
    assert month_label("2026-03") == "März 2026"
    assert period_label(months, months) == "November 2025 bis Januar 2026"
    assert period_label(["2025-12"], months) == "Dezember 2025"
    assert period_label(["2026-01", "2025-11"], months) == "2 von 3 Monaten (November 2025 bis Januar 2026)"
