import numpy as np
import pandas as pd
from cluster import cluster_stations, cluster_summary, order_by_share, pca_2d, profile_matrix


def synthetic_hours():
    rows = []
    for eva, base in [("08000001", 0.1), ("08000002", 0.1), ("08000003", 0.4), ("08000004", 0.4)]:
        for h in range(24):
            if eva == "08000002" and h == 3:
                continue  # missing hour
            n = 300
            rows.append({"eva": eva, "hour": h, "n_stops": n, "n_valid": n, "sum_delay": 0, "n_delayed": int(n * base), "n_canceled": 0})
    return pd.DataFrame(rows)


def test_profile_matrix_fills_missing_hour_and_filters():
    p = profile_matrix(synthetic_hours(), min_stops=1000)
    assert p.shape == (4, 24) and not p.isna().any().any()
    assert profile_matrix(synthetic_hours(), min_stops=100000).empty
    assert np.allclose(profile_matrix(synthetic_hours(), min_stops=1000, mode="relativ").mean(axis=1), 0)


def test_clusters_and_pca():
    p = profile_matrix(synthetic_hours(), min_stops=1000)
    labels = cluster_stations(p, k=2)
    assert labels.loc["08000001"] == labels.loc["08000002"] != labels.loc["08000003"]
    assert cluster_stations(p, k=2, method="ward").nunique() == 2
    coords, ratios = pca_2d(p)
    assert list(coords.columns) == ["pc1", "pc2"] and len(ratios) == 2


def test_thin_hours_count_as_missing_and_clusters_are_ordered_by_level():
    h = synthetic_hours()
    h.loc[(h.eva == "08000001") & (h.hour == 5), ["n_valid", "n_delayed"]] = [3, 3]  # 100 % from 3 stops
    p = profile_matrix(h, min_stops=1000)
    assert p.loc["08000001", 5] == p.loc["08000001", 6]  # filled with the station mean, not 1.0
    labels = cluster_stations(p, k=2)
    assert labels.loc["08000001"] == 0 and labels.loc["08000003"] == 1  # cluster 0 = least delayed
    assert labels.equals(cluster_stations(p, k=2))  # deterministic


def test_cluster_summary():
    h = synthetic_hours()
    p = profile_matrix(h, min_stops=1000)
    info = h.groupby("eva")[["n_stops", "n_valid", "n_delayed"]].sum().assign(name=["A", "B", "C", "D"])
    s = cluster_summary(p, cluster_stations(p, k=2), info)
    assert list(s.columns) == ["cluster", "n_stations", "share_delayed", "examples"]
    assert s["n_stations"].tolist() == [2, 2] and abs(s.loc[0, "share_delayed"] - 0.1) < 1e-9
    assert s.loc[1, "examples"] in ("C, D", "D, C")


def test_order_by_share_for_relative_profiles():
    h = synthetic_hours()
    p = profile_matrix(h, min_stops=1000, mode="relativ")  # every mean is 0: the level is gone
    info = h.groupby("eva")[["n_valid", "n_delayed"]].sum()
    labels = order_by_share(cluster_stations(p, k=2), info)
    assert labels.loc["08000001"] == 0 or labels.nunique() == 1
    flipped = pd.Series([1, 1, 0, 0], index=p.index)
    assert order_by_share(flipped, info).tolist() == [0, 0, 1, 1]


def test_ensure_sklearn_refetches_the_dependencies_in_pyodide(monkeypatch):
    """A failed scipy download leaves scikit-learn marked as loaded; the retry must name scipy itself."""
    import asyncio
    import builtins
    import sys
    import types

    import cluster

    asked = []

    async def load_package(names):
        asked.append(list(names))

    real_import = builtins.__import__
    tries = {"n": 0}

    def fake_import(name, *args, **kwargs):
        if name == "sklearn" and tries["n"] == 0:
            tries["n"] += 1
            raise ImportError("scipy missing")
        return real_import(name, *args, **kwargs)

    for name in [m for m in sys.modules if m.split(".")[0] in ("sklearn", "scipy", "joblib", "threadpoolctl")]:
        monkeypatch.setitem(sys.modules, name, sys.modules[name])  # the retry drops them; put them back afterwards
    monkeypatch.setattr(sys, "platform", "emscripten")
    monkeypatch.setitem(sys.modules, "pyodide_js", types.SimpleNamespace(loadPackage=load_package))
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert asyncio.run(cluster.ensure_sklearn()) is True
    assert asked == [cluster.SKLEARN_PACKAGES] and "scipy" in asked[0]
