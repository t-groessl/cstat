"""An explainable model of delay for the Vorhersage tab: logistic regression on the stop sample.

Pure pandas plus scikit-learn (no Shiny), so it is tested directly. Input is the sample after
stats.prepare_factors, valid stops only. The model describes how the factors go together with
delay in the sample; it is not a forecast. scikit-learn is imported inside the functions (see
cluster.py: the app loads it only when a tab needs it).

Each factor is one-hot coded against its most common level (the reference), so a coefficient
reads as "log-odds of delay compared with the reference level, the other factors held fixed".
The previous stop's departure delay enters in minutes, clipped to 0..PREV_CAP, with a flag for
"not reported". class_weight="balanced" moves the intercept by log((1 - p) / p) for a share p of
delayed stops; predict_one moves it back, so its probabilities are on the scale of the data.
"""
import math
import warnings

import numpy as np
import pandas as pd

from stats import FACTORS

# is_major is left out: it is exactly station categories 1 and 2, so the category carries it.
MODEL_FACTORS = ["train_category", "hour_band", "weekday", "is_holiday", "station_category"]
PREV = "prev_dep_delay"
PREV_CAP = 60  # minutes
PREV_STEP = 10  # the coefficient chart shows the previous delay per 10 minutes
MAX_ROWS = 100_000  # fit on at most this many stops (fixed seed); more changes the AUC in the third digit
MIN_ROWS = 200
TEST_SHARE = 0.2
PREV_LABEL = f"Verspätung am vorherigen Halt (je {PREV_STEP} min)"
PREV_MISSING_LABEL = "Vorheriger Halt ohne gemeldete Abfahrt"


def _numeric(x: pd.DataFrame) -> np.ndarray:
    """prev_dep_delay -> [minutes clipped to 0..PREV_CAP with missing as 0, missing flag]."""
    p = pd.to_numeric(x[PREV], errors="coerce").astype(float)
    return np.column_stack([p.fillna(0).clip(0, PREV_CAP).to_numpy(), p.isna().to_numpy(dtype=float)])


def _frame(df: pd.DataFrame) -> pd.DataFrame:
    """Model input: factor levels as plain strings, prev_dep_delay as float with NaN."""
    out = df[MODEL_FACTORS].astype(str)
    out[PREV] = pd.to_numeric(df[PREV], errors="coerce").astype(float)
    return out


def _pipeline(levels: dict[str, list[str]], with_prev: bool):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import FunctionTransformer, OneHotEncoder

    factors = list(levels)
    parts = [("cat", OneHotEncoder(categories=[levels[f] for f in factors], drop="first",
                                   handle_unknown="error", sparse_output=False), factors)]
    if with_prev:
        parts.append(("num", FunctionTransformer(_numeric), [PREV]))
    return Pipeline([("prep", ColumnTransformer(parts)),
                     ("lr", LogisticRegression(max_iter=500, class_weight="balanced"))])


def fit_model(df: pd.DataFrame):
    """Fit on 80 % of the valid stops in `df`, score on the other 20 % (random_state=0).

    Returns the pipeline and metrics: auc and accuracy on the held-out stops, n_train,
    share_delayed (in the fitted stops) and auc_factors_only, the AUC of the same model without
    the previous stop's delay. Raises ValueError when the selection cannot be fitted.
    """
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import train_test_split

    valid = df[df["delayed"].notna()]
    if len(valid) > MAX_ROWS:
        valid = valid.sample(MAX_ROWS, random_state=0)
    y = valid["delayed"].astype(bool).to_numpy()
    if len(valid) < MIN_ROWS or y.all() or not y.any():
        raise ValueError("too few stops, or only one outcome, to fit a model")
    x = _frame(valid)
    x_tr, x_te, y_tr, y_te = train_test_split(x, y, test_size=TEST_SHARE, random_state=0, stratify=y)
    # Reference = most common level in the training part; levels absent there cannot be coded.
    levels = {}
    for f in MODEL_FACTORS:
        counts = x_tr[f].value_counts()
        order = [lv for lv in valid[f].cat.categories if lv in counts.index]
        ref = counts.index[0]
        levels[f] = [ref] + [lv for lv in order if lv != ref]
    keep = np.all([x_te[f].isin(levels[f]).to_numpy() for f in MODEL_FACTORS], axis=0)
    x_te, y_te = x_te[keep], y_te[keep]

    with warnings.catch_warnings():  # local scipy is newer than sklearn 1.6 expects ("iprint"); harmless
        warnings.simplefilter("ignore")
        pipe = _pipeline(levels, with_prev=True).fit(x_tr, y_tr)
        plain = _pipeline(levels, with_prev=False).fit(x_tr[MODEL_FACTORS], y_tr)

    share = float(y_tr.mean())
    pipe.levels_ = levels
    pipe.shift_ = math.log((1 - share) / share)
    pipe.defaults_ = {f: levels[f][0] for f in MODEL_FACTORS}
    two_classes = 0 < y_te.sum() < len(y_te)
    metrics = {
        "auc": float(roc_auc_score(y_te, pipe.decision_function(x_te))) if two_classes else float("nan"),
        "auc_factors_only": float(roc_auc_score(y_te, plain.decision_function(x_te[MODEL_FACTORS])))
        if two_classes else float("nan"),
        "accuracy": float((pipe.predict(x_te) == y_te).mean()) if len(y_te) else float("nan"),
        "n_train": int(len(x_tr)),
        "share_delayed": share,
    }
    return pipe, metrics


def predict_one(pipe, **features) -> float:
    """Probability that a stop with these features arrives delayed, on the scale of the data.

    Factors not given take their reference level, prev_dep_delay defaults to 0 (None/NaN: not
    reported). A level the model has not seen raises ValueError.
    """
    row = {**pipe.defaults_, PREV: 0.0}
    row.update(features)
    for f in MODEL_FACTORS:
        row[f] = str(row[f])
        if row[f] not in pipe.levels_[f]:
            raise ValueError(f"{FACTORS[f]}: {row[f]} kommt in den Daten des Modells nicht vor")
    p = row[PREV]
    row[PREV] = float("nan") if p is None or pd.isna(p) else float(p)
    logit = float(pipe.decision_function(pd.DataFrame([row]))[0]) - pipe.shift_
    return 1 / (1 + math.exp(-logit))


def coefficients(pipe) -> pd.DataFrame:
    """feature (German label), coef, reference, factor; sorted by |coef|, largest first.

    Factor levels: log-odds against the reference level. The previous delay: per PREV_STEP minutes.
    """
    lr = pipe.named_steps["lr"]
    coef = lr.coef_[0]
    rows, i = [], 0
    for f, lv in pipe.levels_.items():
        for level in lv[1:]:
            rows.append({"feature": f"{FACTORS[f].split(' (')[0]}: {level}", "coef": coef[i],
                         "reference": lv[0], "factor": f})
            i += 1
    if len(coef) > i:  # the previous stop's delay
        rows.append({"feature": PREV_LABEL, "coef": coef[i] * PREV_STEP, "reference": "0 min", "factor": PREV})
        rows.append({"feature": PREV_MISSING_LABEL, "coef": coef[i + 1], "reference": "gemeldet", "factor": PREV})
    out = pd.DataFrame(rows, columns=["feature", "coef", "reference", "factor"])
    out["coef"] = out["coef"].astype(float)
    return out.iloc[out["coef"].abs().sort_values(ascending=False, kind="stable").index].reset_index(drop=True)
