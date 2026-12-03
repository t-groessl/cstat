"""Stations clustered by their delay profile over the day (Cluster tab).

Pure pandas plus scikit-learn (no Shiny), so it is tested directly. A profile is the share of
delayed stops per hour 0-23 over the whole year. Hours with fewer than MIN_VALID valid stops
count as missing and get the station's mean, so a night hour with three stops cannot dominate
a profile. scikit-learn is imported inside the functions: the app loads it only when the tab is
opened (in the browser it may need a second fetch, see app.py).
"""
import numpy as np
import pandas as pd

from loader import MIN_VALID

HOURS = list(range(24))
SKLEARN_PACKAGES = ["openblas", "scipy", "joblib", "threadpoolctl", "scikit-learn"]  # Pyodide 0.27 names


def profile_matrix(hour_table: pd.DataFrame, min_stops: int = 5000, mode: str = "absolut",
                   key: str = "eva") -> pd.DataFrame:
    """Index `key`, columns 0-23 = share delayed per hour, for stations with >= min_stops valid stops.

    mode="relativ" subtracts each station's mean, so only the shape over the day remains.
    """
    g = hour_table.groupby([key, "hour"], as_index=False)[["n_valid", "n_delayed"]].sum()
    total = g.groupby(key)["n_valid"].sum()
    g = g[g[key].isin(total[total >= max(min_stops, 1)].index)]
    if g.empty:
        return pd.DataFrame(columns=HOURS, dtype=float).rename_axis(key)
    share = (g["n_delayed"] / g["n_valid"]).where(g["n_valid"] >= MIN_VALID)
    wide = g.assign(share=share).pivot(index=key, columns="hour", values="share").reindex(columns=HOURS)
    wide = wide.apply(lambda row: row.fillna(row.mean()), axis=1).dropna()  # no valid hour at all: dropped
    if mode == "relativ":
        wide = wide.sub(wide.mean(axis=1), axis=0)
    wide.columns = HOURS
    return wide.astype(float)


def cluster_stations(profiles: pd.DataFrame, k: int, method: str = "kmeans") -> pd.Series:
    """Labels 0..k-1 indexed like `profiles`; 0 is the cluster with the lowest mean profile.

    The fitted labels are arbitrary, so they are renumbered by level (ties: larger cluster first);
    colours and names then stay with the same kind of station when k or the method changes.
    """
    from sklearn.cluster import AgglomerativeClustering, KMeans

    x = profiles.to_numpy(dtype=float)
    if method == "ward":
        raw = AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(x)
    else:
        raw = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(x)
    raw = pd.Series(raw, index=profiles.index)
    level = profiles.mean(axis=1).groupby(raw).mean().round(9)
    size = raw.value_counts()
    order = sorted(level.index, key=lambda c: (level[c], -size[c], c))
    return raw.map({c: i for i, c in enumerate(order)}).rename("cluster")


def order_by_share(labels: pd.Series, station_info: pd.DataFrame) -> pd.Series:
    """Renumber clusters by their pooled share of delayed stops (0 = lowest), so the numbers also mean
    something for relative profiles, whose means are all 0. station_info: n_valid, n_delayed per station."""
    info = station_info.reindex(labels.index)
    pooled = info.groupby(labels)[["n_delayed", "n_valid"]].sum()
    share = (pooled["n_delayed"] / pooled["n_valid"].where(pooled["n_valid"] > 0)).fillna(0)
    order = sorted(share.index, key=lambda c: (share[c], c))
    return labels.map({c: i for i, c in enumerate(order)}).rename("cluster")


def pca_2d(profiles: pd.DataFrame) -> tuple[pd.DataFrame, list[float]]:
    """First two principal components of the profiles, and their explained variance ratios."""
    from sklearn.decomposition import PCA

    pca = PCA(n_components=2, random_state=0)
    coords = pca.fit_transform(profiles.to_numpy(dtype=float))
    out = pd.DataFrame(coords, index=profiles.index, columns=["pc1", "pc2"])
    return out, [float(r) for r in pca.explained_variance_ratio_]


def cluster_summary(profiles: pd.DataFrame, labels: pd.Series, station_info: pd.DataFrame) -> pd.DataFrame:
    """Per cluster: stations, pooled share delayed and the three stations with most stops.

    station_info: indexed like `profiles`, with n_stops, n_valid, n_delayed and name.
    """
    info = station_info.reindex(profiles.index).assign(cluster=labels)
    rows = []
    for c, part in info.groupby("cluster", sort=True):
        top = part.sort_values(["n_stops", "name"], ascending=[False, True])["name"].head(3)
        rows.append({"cluster": int(c), "n_stations": len(part),
                     "share_delayed": float(part["n_delayed"].sum() / part["n_valid"].sum())
                     if part["n_valid"].sum() else np.nan,
                     "examples": ", ".join(top.astype(str))})
    return pd.DataFrame(rows, columns=["cluster", "n_stations", "share_delayed", "examples"])


async def ensure_sklearn() -> bool | str:
    """True once scikit-learn imports; otherwise a German message for the tab.

    In the browser a cold load sometimes loses package downloads (connection resets seen on
    GitHub Pages); then the package is fetched once more through Pyodide before giving up.
    """
    try:
        import sklearn  # noqa: F401
        return True
    except ImportError:
        import sys
        if sys.platform != "emscripten":
            return "scikit-learn ist nicht installiert."
    try:
        import importlib
        import sys

        import pyodide_js  # only available in Pyodide

        for name in [m for m in sys.modules if m.split(".")[0] in ("sklearn", "scipy", "joblib", "threadpoolctl")]:
            del sys.modules[name]  # half-imported modules from the failed attempt
        # Name the dependencies: after a failed scipy download Pyodide counts scikit-learn as loaded and
        # would not fetch scipy again for loadPackage(["scikit-learn"]) alone.
        await pyodide_js.loadPackage(SKLEARN_PACKAGES)
        importlib.invalidate_caches()
        import sklearn  # noqa: F401, F811
        return True
    except Exception:
        return "scikit-learn konnte nicht geladen werden. Bitte die Seite neu laden."
