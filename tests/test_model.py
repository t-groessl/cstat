import numpy as np
import pandas as pd
import pytest
from model import coefficients, fit_model, predict_one
from stats import prepare_factors


def _sample(n: int = 2000, seed: int = 0) -> pd.DataFrame:
    """Stops shaped like the app's sample after prepare_factors; prev_dep_delay drives delayed."""
    rng = np.random.default_rng(seed)
    prev = rng.exponential(4, n).round()
    prev[rng.random(n) < 0.05] = np.nan
    late = rng.random(n) < np.where(np.isnan(prev), 0.15, 1 / (1 + np.exp(-(prev - 6) / 2)))
    raw = pd.DataFrame({
        "hour": rng.integers(0, 24, n), "weekday": rng.integers(1, 8, n), "month": "2026-01",
        "is_holiday": pd.array(rng.random(n) < 0.03, dtype="boolean"),
        "station_category": pd.array(rng.integers(1, 8, n), dtype="Int64"),
        "is_major": pd.array(rng.random(n) < 0.1, dtype="boolean"),
        "train_category": rng.choice(["Regionalverkehr", "S-Bahn", "Fernverkehr"], n, p=[0.5, 0.35, 0.15]),
        "prev_dep_delay": pd.array(prev, dtype="Float64"),
        "arr_delay": pd.array(np.where(late, 8.0, 1.0), dtype="Float64"),
        "delayed": pd.array(late, dtype="boolean")})
    return prepare_factors(raw)


def test_fit_model_returns_auc_above_chance():
    pipe, metrics = fit_model(_sample())
    assert metrics["auc"] > 0.75
    assert 0.5 < metrics["accuracy"] <= 1
    assert metrics["n_train"] == 1600
    assert 0.4 <= metrics["auc_factors_only"] < metrics["auc"]  # the factors are noise here


def test_predict_one_moves_with_prev_delay():
    pipe, _ = fit_model(_sample())
    assert predict_one(pipe, prev_dep_delay=30) > predict_one(pipe, prev_dep_delay=0)


def test_predict_one_is_on_the_scale_of_the_data():
    """class_weight="balanced" moves the intercept; predict_one undoes that, so the mean is near the share."""
    df = _sample(4000, seed=1)
    pipe, metrics = fit_model(df)
    rows = df.head(400)
    mean_p = np.mean([predict_one(pipe, **{f: r[f] for f in pipe.levels_}, prev_dep_delay=r["prev_dep_delay"])
                      for _, r in rows.iterrows()])
    assert mean_p == pytest.approx(rows["delayed"].astype(float).mean(), abs=0.05)
    assert metrics["share_delayed"] == pytest.approx(df["delayed"].astype(float).mean(), abs=0.02)


def test_predict_one_defaults_and_unknown_level():
    pipe, _ = fit_model(_sample())
    assert 0 < predict_one(pipe) < 1
    with pytest.raises(ValueError):
        predict_one(pipe, train_category="Bus/SEV")  # no stop of that level in the fit


def test_coefficients_sorted_by_size_with_readable_names():
    pipe, _ = fit_model(_sample())
    co = coefficients(pipe)
    assert list(co.columns[:2]) == ["feature", "coef"]
    assert co["coef"].abs().is_monotonic_decreasing
    assert co["feature"].iloc[0] == "Verspätung am vorherigen Halt (je 10 min)"
    assert "Zugkategorie: S-Bahn" in set(co["feature"])
    assert not co["feature"].str.startswith("Großer Bahnhof").any()  # it is station categories 1 and 2
    assert co.set_index("feature").loc["Zugkategorie: S-Bahn", "reference"] == "Regionalverkehr"  # the most common level


def test_fit_model_rejects_a_selection_it_cannot_fit():
    df = _sample(300)
    with pytest.raises(ValueError):
        fit_model(df.head(50))
    with pytest.raises(ValueError):
        fit_model(df.assign(delayed=pd.array([False] * len(df), dtype="boolean")))
