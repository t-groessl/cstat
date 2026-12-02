"""Tables and facts for the Datenqualität tab, from data_quality, dq_daily, collector_runs and stations.

Pure pandas (no Shiny), so it is tested directly. "Nicht gemeldet" means an arrival label that is a
plan copy (R2: the planned time was copied in, the delay reads 0) or a stale DB forecast (T5); both
come from gaps in the collector runs and are left out of every delay figure in the app.
"""
import pandas as pd

from loader import MONTH_NAMES, WEEKDAY_LABELS

GAP_LIMIT_H = 7  # DB's feed keeps a stop for about 6-7 h; longer gaps between runs lose labels


def bad_share(df: pd.DataFrame) -> pd.Series:
    """Share of arrival labels that were not reported (plan copy or stale forecast); NaN without labels."""
    return (df["n_plan_copy"] + df["n_stale"]) / df["n_arr_labels"].where(df["n_arr_labels"] > 0)


def quality_table(dq: pd.DataFrame) -> pd.DataFrame:
    """data_quality per month with German column names; percents as numbers (one decimal) so the grid sorts."""
    def pct(num: pd.Series, den: pd.Series) -> pd.Series:
        return (100 * num / den.where(den > 0)).round(1)

    return pd.DataFrame({
        "Monat": dq["month"].map(lambda m: f"{MONTH_NAMES[int(m[5:]) - 1][:3]}\u00a0{m[:4]}"),  # never wraps
        "Halte": dq["n_stops"],
        "Bahnhöfe": dq["n_stations"],
        "Fehlende Stunden": dq["hours_expected"] - dq["hours_with_data"],
        "Stunden ohne Fahrplandaten": dq["n_planless_hours"],
        "Ausfälle (%)": pct(dq["n_canceled"], dq["n_stops"]),
        "Ersatzzüge (%)": pct(dq["n_replacement"], dq["n_stops"]),
        "Ohne Planeintrag (%)": pct(dq["n_no_plan"], dq["n_stops"]),
        "Ohne Ankunftsverspätung (%)": pct(dq["n_no_arrival"], dq["n_stops"]),
        "Ankunft gemeldet (%)": (100 * (1 - bad_share(dq))).round(1),
        "Ohne Zugart (entfernt)": dq["n_untyped"],
    })


def _day(d: pd.Timestamp) -> str:
    return f"{WEEKDAY_LABELS[d.isoweekday() - 1]}\u00a0{d:%d.%m.%Y}"  # never wraps in the grid


def worst_days(daily: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """The n days with the largest share of unreported arrival labels, worst first."""
    d = daily.assign(bad=bad_share(daily)).dropna(subset=["bad"]).nlargest(n, "bad")
    return pd.DataFrame({
        "Tag": d["date"].map(_day),
        "Nicht gemeldet (%)": (100 * d["bad"]).round(1),
        "Plankopien": d["n_plan_copy"],
        "Veraltete Prognosen": d["n_stale"],
    }).reset_index(drop=True)


def label_facts(dq: pd.DataFrame, daily: pd.DataFrame, runs: pd.DataFrame) -> dict:
    """The numbers the label story quotes, computed rather than copied into the text."""
    gaps = runs.dropna(subset=["gap_h"])
    over = gaps[gaps["gap_h"] > GAP_LIMIT_H]["run_start"].dt.strftime("%Y-%m").value_counts()
    share = bad_share(daily)
    worst = daily.loc[share.idxmax()]
    reported = 1 - bad_share(dq)
    below = dq["month"][(reported < 0.99).to_numpy()]
    counts = pd.Series({m: int(over.get(m, 0)) for m in dq["month"]})
    rising = counts.index[counts > 5]
    return {
        "median_gap_h": float(gaps["gap_h"].median()),
        "gaps_over_7h": counts.to_dict(),
        "gaps_rise": rising[0] if len(rising) else None,  # first month with more than 5 gaps over 7 h
        "first_below_99": below.iloc[0] if len(below) else None,  # first month under 99 % reported
        "worst_day": f"{worst['date']:%d.%m.%Y}",
        "worst_share": float(share.max()),
        "bad_days": int((share > 0.05).sum()),
        "n_days": int(share.notna().sum()),
        "lowest_month": dq["month"].iloc[int(reported.to_numpy().argmin())],
        "lowest_share": float(reported.min()),
        "reported": dict(zip(dq["month"], reported.astype(float))),
    }


def unmatched_stations(stations: pd.DataFrame, manifest: dict, total_stops: int, n: int = 5) -> dict:
    """Stations without db-stations coordinates: count and stops from the manifest, the n largest by stops."""
    u = manifest["unmatched_stations"]
    largest = stations[~stations["matched"].astype(bool)].nlargest(n, "n_stops")["name"].tolist()
    return {"count": int(u["count"]), "stops": int(u["stops"]),
            "share": u["stops"] / total_stops if total_stops else float("nan"), "largest": largest}
