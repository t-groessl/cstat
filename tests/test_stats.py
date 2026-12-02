import numpy as np
import pandas as pd
import pytest
from stats import association_table, contingency, correlation_ratio, cramers_v, hour_band, prepare_factors, woe_iv


def test_cramers_v_extremes():
    x = pd.Series(["a"] * 50 + ["b"] * 50)
    assert cramers_v(x, x) == pytest.approx(1.0, abs=1e-6)
    y = pd.Series(["u", "v"] * 50)
    assert cramers_v(x, y) == pytest.approx(0.0, abs=1e-6)


def test_correlation_ratio_extremes():
    g = pd.Series(["a"] * 10 + ["b"] * 10)
    assert correlation_ratio(g, pd.Series([1.0] * 10 + [5.0] * 10)) == pytest.approx(1.0)
    assert correlation_ratio(g, pd.Series([1.0, 5.0] * 10)) == pytest.approx(0.0)


def test_woe_iv_direction():
    factor = pd.Series(["x"] * 100 + ["y"] * 100)
    target = pd.Series([True] * 80 + [False] * 20 + [True] * 20 + [False] * 80)
    table, iv = woe_iv(factor, target)
    assert table.set_index("level").loc["x", "woe"] > 0 > table.set_index("level").loc["y", "woe"]
    assert iv > 1.0


def test_hour_band_and_factors():
    assert hour_band(pd.Series([0, 6, 10, 16, 20])).astype(str).tolist() == ["Nacht (0–5)", "Morgen (6–9)", "Tag (10–15)", "Abend (16–19)", "Spätabend (20–23)"]
    df = pd.DataFrame({"hour": [8, 18], "weekday": [1, 6], "month": ["2026-01"] * 2, "is_holiday": [False, True], "station_category": [1, None], "is_major": [True, False], "train_category": ["S-Bahn", "Fernverkehr"], "prev_dep_delay": [10, None], "arr_delay": [7, 0], "delayed": [True, False]})
    f = prepare_factors(df)
    assert f.prev_delayed.tolist() == ["ja", "unbekannt"]
    t = association_table(f)
    assert list(t.columns) == ["factor", "label", "cramers_v", "eta2", "iv"] and len(t) == 8
    assert contingency(f, "train_category").shape == (2, 2)


def _sample(n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    delay = rng.integers(-2, 30, n)
    return pd.DataFrame({
        "hour": rng.integers(0, 24, n).astype("int8"), "weekday": rng.integers(1, 8, n).astype("int8"),
        "month": rng.choice(["2025-11", "2025-12", "2026-01"], n), "is_holiday": rng.random(n) < 0.1,
        "station_category": pd.array(rng.choice([1, 2, 5, None], n), dtype="Int8"), "is_major": rng.random(n) < 0.2,
        "train_category": rng.choice(["Fernverkehr", "Regionalverkehr", "S-Bahn"], n),
        "prev_dep_delay": pd.array(np.where(rng.random(n) < 0.1, None, delay - 1), dtype="Int16"),
        "arr_delay": pd.array(delay, dtype="Int16"), "delayed": pd.array(delay >= 6, dtype="boolean")})


def test_factor_labels_are_readable_and_ordered():
    f = prepare_factors(_sample())
    assert set(f["station_category"].astype(str)) == {"1", "2", "5", "unbekannt"}
    assert list(f["weekday"].cat.categories) == ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    assert list(f["month"].cat.categories) == ["Nov 25", "Dez 25", "Jan 26"]
    assert list(contingency(f, "station_category").index) == ["1", "2", "5", "unbekannt"]
    assert list(contingency(f, "is_holiday").columns) == ["nicht verspätet", "verspätet"]
    table, _ = woe_iv(f["hour_band"], f["delayed"])
    assert table["level"].tolist() == [b for b in hour_band(pd.Series(range(24))).cat.categories if b in set(table.level)]


def test_degenerate_inputs_stay_finite():
    f = prepare_factors(_sample().assign(train_category="S-Bahn", delayed=False, arr_delay=pd.array([3] * 400, dtype="Int16")))
    assert cramers_v(f["train_category"], f["delayed"]) == 0.0  # one level on each side
    assert correlation_ratio(f["hour_band"], f["arr_delay"]) == 0.0  # no variance at all
    table, iv = woe_iv(f["weekday"], f["delayed"])  # no delayed stop at all
    assert np.isfinite(iv) and np.isfinite(table["woe"]).all()
    t = association_table(f)
    assert t[["cramers_v", "eta2", "iv"]].notna().all().all()
    assert contingency(f, "train_category").shape == (1, 2)  # both target columns kept
