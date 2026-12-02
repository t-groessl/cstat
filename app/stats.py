"""Measures of association for the Zusammenhänge tab, computed on the stop sample.

Pure pandas and numpy (no Shiny, no scipy), so it is tested directly. The target is `delayed`
(arrival at least DELAY_THRESHOLD minutes late); only stops with a reported arrival count.
Factor columns become ordered categoricals of German labels, with "unbekannt" last, so every
chart shows the levels in their natural order.
"""
import numpy as np
import pandas as pd

from loader import CATEGORIES, DELAY_THRESHOLD, MONTH_NAMES, WEEKDAY_LABELS

FACTORS: dict[str, str] = {
    "train_category": "Zugkategorie",
    "hour_band": "Tageszeit",
    "weekday": "Wochentag",
    "month": "Monat",
    "is_holiday": "Feiertag (im Bundesland)",
    "station_category": "Bahnhofskategorie",
    "is_major": "Großer Bahnhof (DB-Kategorie 1–2)",
    "prev_delayed": "Vorheriger Halt verspätet",
}
HOUR_BANDS = ["Nacht (0–5)", "Morgen (6–9)", "Tag (10–15)", "Abend (16–19)", "Spätabend (20–23)"]
UNKNOWN = "unbekannt"
TARGET_LABELS = {False: "nicht verspätet", True: "verspätet"}


def hour_band(hour: pd.Series) -> pd.Series:
    """Hour 0-23 -> ordered band label."""
    return pd.cut(hour.astype(int), [-1, 5, 9, 15, 19, 23], labels=HOUR_BANDS, ordered=True)


def _ordered(labels: pd.Series, levels: list[str]) -> pd.Series:
    """Ordered categorical over `levels`, missing values as UNKNOWN (added last only if it occurs)."""
    out = labels.astype(object).where(labels.notna(), UNKNOWN)
    cats = levels + ([UNKNOWN] if (out == UNKNOWN).any() and UNKNOWN not in levels else [])
    return pd.Series(pd.Categorical(out, categories=cats, ordered=True), index=labels.index)


def _yes_no(flag: pd.Series) -> pd.Series:
    return flag.astype("boolean").map({True: "ja", False: "nein"})


def _month_label(m: str) -> str:
    return f"{MONTH_NAMES[int(m[5:]) - 1][:3]} {m[2:4]}"


def prepare_factors(df: pd.DataFrame) -> pd.DataFrame:
    """The sample with every FACTORS column as an ordered categorical of labels.

    Adds hour_band and prev_delayed (previous stop's departure at least DELAY_THRESHOLD late:
    "ja"/"nein", "unbekannt" when that departure was not reported). Run it once on the whole
    sample; the result keeps the index, so filters can select rows from it afterwards.
    """
    out = df.copy()
    out["hour_band"] = hour_band(out["hour"])
    out["train_category"] = _ordered(out["train_category"], [c for c in CATEGORIES])
    out["weekday"] = _ordered(out["weekday"].astype(int).map(lambda d: WEEKDAY_LABELS[d - 1]), list(WEEKDAY_LABELS))
    months = sorted(out["month"].dropna().unique())
    out["month"] = _ordered(out["month"].map(_month_label), [_month_label(m) for m in months])
    out["is_holiday"] = _ordered(_yes_no(out["is_holiday"]), ["nein", "ja"])
    out["is_major"] = _ordered(_yes_no(out["is_major"]), ["nein", "ja"])
    cat = pd.to_numeric(out["station_category"], errors="coerce").astype("Int64")
    out["station_category"] = _ordered(cat.astype("string"), [str(c) for c in range(1, 8)])  # "1", not "1.0"
    prev = pd.to_numeric(out["prev_dep_delay"], errors="coerce")
    out["prev_delayed"] = _ordered(_yes_no(prev >= DELAY_THRESHOLD).where(prev.notna()), ["nein", "ja"])
    return out


def _table(x: pd.Series, y: pd.Series) -> np.ndarray:
    """Crosstab counts without empty rows or columns (unused categories)."""
    ct = pd.crosstab(x, y).to_numpy(dtype=float)
    return ct[ct.sum(axis=1) > 0][:, ct.sum(axis=0) > 0]


def cramers_v(x: pd.Series, y: pd.Series) -> float:
    """Cramér's V from the chi² of the crosstab; 0.0 when either side has fewer than two levels."""
    ct = _table(x, y)
    k = min(ct.shape) - 1
    if k < 1:
        return 0.0
    n = ct.sum()
    expected = np.outer(ct.sum(axis=1), ct.sum(axis=0)) / n
    keep = expected > 0
    chi2 = (((ct - expected) ** 2)[keep] / expected[keep]).sum()
    return float(np.sqrt(chi2 / (n * k)))


def correlation_ratio(groups: pd.Series, values: pd.Series) -> float:
    """η²: between-group sum of squares / total sum of squares; 0.0 without variance."""
    v = pd.to_numeric(values, errors="coerce").astype(float)
    ok = v.notna()
    v, g = v[ok], groups[ok]
    total = float(((v - v.mean()) ** 2).sum())
    if total == 0:
        return 0.0
    stats = v.groupby(g, observed=True).agg(["count", "mean"])
    between = float((stats["count"] * (stats["mean"] - v.mean()) ** 2).sum())
    return between / total


def woe_iv(factor: pd.Series, target: pd.Series) -> tuple[pd.DataFrame, float]:
    """Weight of evidence per level and information value; event = delayed.

    WoE > 0: the level has more delayed stops than the sample as a whole. 0.5 is added to the
    delayed and the not-delayed count of each level, so empty cells stay finite.
    """
    t = target.astype(bool)
    g = t.groupby(factor, observed=True).agg(["count", "sum"])
    events = g["sum"] + 0.5
    non_events = g["count"] - g["sum"] + 0.5
    dist_e, dist_n = events / events.sum(), non_events / non_events.sum()
    woe = np.log(dist_e / dist_n)
    table = pd.DataFrame({
        "level": g.index.astype(str), "n": g["count"].to_numpy(), "n_delayed": g["sum"].to_numpy(),
        "share_delayed": (g["sum"] / g["count"]).to_numpy(), "woe": woe.to_numpy(),
        "iv": ((dist_e - dist_n) * woe).to_numpy()})
    return table, float(table["iv"].sum())


def association_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per factor: Cramér's V with delayed, η² with arr_delay, IV for delayed; strongest V first."""
    target = df["delayed"].astype(bool)
    rows = [{"factor": f, "label": label, "cramers_v": cramers_v(df[f], target),
             "eta2": correlation_ratio(df[f], df["arr_delay"]), "iv": woe_iv(df[f], target)[1]}
            for f, label in FACTORS.items()]
    out = pd.DataFrame(rows, columns=["factor", "label", "cramers_v", "eta2", "iv"])
    return out.sort_values("cramers_v", ascending=False, kind="stable").reset_index(drop=True)


def contingency(df: pd.DataFrame, factor: str) -> pd.DataFrame:
    """Counts of factor level x delayed, levels in their order, both target columns always present."""
    ct = pd.crosstab(df[factor], df["delayed"].astype(bool)).reindex(columns=[False, True], fill_value=0)
    ct = ct[ct.sum(axis=1) > 0].rename(columns=TARGET_LABELS)
    ct.index = ct.index.astype(str)
    ct.columns.name = None
    return ct
