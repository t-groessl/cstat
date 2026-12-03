import pandas as pd
import plotly.graph_objects as go
import pytest
from charts import CATEGORY_COLORS, DELAY_SCALE, GAIN_SCALE, base_layout, empty_figure
from loader import CATEGORIES


def test_palette():
    assert set(CATEGORY_COLORS) == set(CATEGORIES) and len(DELAY_SCALE) == 5 and len(GAIN_SCALE) == 5


def test_layout_helpers():
    assert "Keine Daten" in empty_figure().layout.annotations[0].text
    assert "Archivo" in base_layout(go.Figure()).layout.font.family


def test_heatmap_and_lines(tiny_ratios):
    from charts import daily_line, delay_histogram, heatmap_hour_weekday, line_by_month, boxplot_by_category
    assert heatmap_hour_weekday(tiny_ratios).data[0].type == "heatmap"
    assert len(line_by_month(tiny_ratios, "share_delayed").data) == tiny_ratios.train_category.nunique()
    assert delay_histogram(pd.Series([0, 1, 7, 200]), log_y=True).layout.yaxis.type == "log"
    assert boxplot_by_category(pd.DataFrame({"train_category": ["S-Bahn"], "arr_delay": [3]})).data[0].type == "box"
    assert daily_line(tiny_ratios).layout.xaxis.title.text == "Datum"


def test_heatmap_grid_and_thin_cells(tiny_ratios):
    from charts import heatmap_hour_weekday
    thin = tiny_ratios.assign(n_valid=[5] + [100] * 7)
    hm = heatmap_hour_weekday(thin).data[0]
    assert list(hm.y) == ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"] and list(hm.x) == list(range(24))
    assert pd.isna(hm.z[0][6]) and hm.z[1][7] == 0.1  # Mo 6 h below MIN_VALID -> blank, Di 7 h shown


def test_month_line_is_visible_for_one_month(tiny_ratios):
    from charts import CATEGORY_COLORS, line_by_month
    fig = line_by_month(tiny_ratios[tiny_ratios.month == "2026-01"].drop_duplicates("train_category"), "mean_delay")
    assert all("markers" in t.mode for t in fig.data)
    assert {t.name: t.line.color for t in fig.data}["S-Bahn"] == CATEGORY_COLORS["S-Bahn"]


def test_histogram_collects_both_tails():
    from charts import delay_histogram
    fig = delay_histogram(pd.Series([-60, -6, 0, 5, 6, 200, 771, None], dtype="Int16"), log_y=False)
    bar = fig.data[0]
    n = dict(zip(bar.x, bar.y))
    assert len(n) == 126 and n[-5] == 2 and n[120] == 2 and sum(n.values()) == 7
    assert fig.layout.yaxis.type != "log"
    color = dict(zip(bar.x, bar.marker.color))
    assert color[5] != color[6]  # the threshold separates the colours
    assert any("verspätet ab 6 min" in a.text for a in fig.layout.annotations)


def test_boxplot_is_preaggregated_and_skips_missing():
    from charts import boxplot_by_category
    df = pd.DataFrame({"train_category": ["S-Bahn"] * 101 + ["Bus/SEV"] * 2,
                       "arr_delay": pd.array([*range(100), 700, None, None], dtype="Int16")})
    fig = boxplot_by_category(df)
    assert len(fig.data) == 1 and fig.data[0].y is None  # Bus/SEV has no delays; no raw points sent
    assert fig.data[0].median[0] == 50 and fig.data[0].upperfence[0] == 99  # 700 lies beyond 1.5 IQR
    assert fig.layout.yaxis.range[1] == 60 and any("Ausreißer" in a.text for a in fig.layout.annotations)


def test_daily_line_breaks_at_gaps_and_marks_holidays(tiny_ratios):
    from charts import daily_line
    fig = daily_line(tiny_ratios.drop_duplicates(["date", "train_category"]), "mean_delay")
    line = next(t for t in fig.data if t.name == "S-Bahn")
    assert len(line.x) == 9 and pd.isna(line.y[1])  # 25 Dec .. 2 Jan, the missing days are gaps
    hol = next(t for t in fig.data if "Feiertag" in t.name)
    assert [pd.Timestamp(x).strftime("%Y-%m-%d") for x in hol.x] == ["2025-12-25"]


def test_end_labels_drop_out_when_they_would_overlap():
    """Two ends are separable against the whole axis, not against the last values."""
    import charts
    fig = go.Figure()
    charts._end_labels(fig, [("a", 1, 4.0), ("b", 1, 3.2), ("c", 1, 12.0)], top=34.0)
    assert not fig.layout.annotations
    charts._end_labels(fig, [("a", 1, 4.0), ("b", 1, 2.5), ("c", 1, 12.0)], top=16.0)
    assert len(fig.layout.annotations) == 3


def test_lines_skip_categories_without_data():
    from charts import daily_line, line_by_month
    d = pd.DataFrame({"month": ["2026-01"] * 2, "date": pd.to_datetime(["2026-01-01"] * 2),
                      "is_holiday_national": [True, True], "train_category": ["S-Bahn", "Bus/SEV"],
                      "n_valid": [500, 0], "share_delayed": [0.1, float("nan")]})
    assert [t.name for t in line_by_month(d, "share_delayed").data] == ["S-Bahn"]
    assert [t.name for t in daily_line(d).data] == ["S-Bahn", "Bundesweiter Feiertag"]


def test_station_and_line_charts():
    from charts import parcoords, route_profile, station_mix, station_profile
    prof = pd.DataFrame({"hour": range(24), "n_valid": [10] * 24, "share_delayed": [0.1] * 24, "mean_delay": [2.0] * 24})
    assert len(station_profile(prof).data) == 2
    mix = pd.DataFrame({"train_category": ["S-Bahn", "Fernverkehr"], "n_stops": [100, 10], "share_delayed": [0.1, 0.4]})
    assert station_mix(mix).data[0].orientation == "h"
    route = pd.DataFrame({"route_pos": [2, 3], "station_name": ["A", "B"], "n_valid": [5, 5], "mean_delay": [1.0, 2.0], "p50_delay": [1, 2], "p90_delay": [3, 4]})
    assert route_profile(route).layout.xaxis.title.text == "Position im Laufweg"
    kpi = pd.DataFrame({"line_key": ["RE 1 -> X"], "n_stops": [10], "mean_delay": [2.0], "p50_delay": [1.0], "p90_delay": [5.0], "share_delayed": [0.2], "share_canceled": [0.01], "delay_gain": [1.5]})
    assert parcoords(kpi).data[0].type == "parcoords"


def test_station_charts_keep_one_axis_per_panel():
    from charts import station_mix, station_profile
    prof = pd.DataFrame({"hour": range(24), "n_valid": [10] * 24, "share_delayed": [0.1] * 24})
    layout = station_profile(prof).layout
    assert layout.yaxis.overlaying is None and layout.yaxis2.overlaying is None
    mix = pd.DataFrame({"train_category": ["S-Bahn", "Fernverkehr"], "n_stops": [100, 10], "n_valid": [90, 9],
                        "share_delayed": [0.1, 0.4]})
    assert list(station_mix(mix).data[0].y) == ["S-Bahn", "Fernverkehr"]  # Fernverkehr on top


def _widget_json(fig: go.Figure) -> None:
    """Serialise a figure the way the widget comm does; json.dumps raises ValueError on NaN in lists."""
    import ipywidgets
    from ipywidgets.widgets.widget import _remove_buffers
    from shinywidgets._serialization import json_packer

    callback = ipywidgets.widgets.widget.Widget._widget_construction_callback
    ipywidgets.widgets.widget.Widget._widget_construction_callback = None  # shinywidgets wants a session
    try:
        state = go.FigureWidget(fig.data, fig.layout).get_state()
    finally:
        ipywidgets.widgets.widget.Widget._widget_construction_callback = callback
    json_packer(_remove_buffers(state)[0])


def test_heatmap_with_empty_cells_survives_widget_serialisation():
    """An empty hour x weekday cell (a station without stops then) must not reach json.dumps as NaN,
    which ends the Shiny session."""
    from charts import heatmap_hour_weekday

    df = pd.DataFrame({"hour": [0, 1], "weekday": [1, 1], "n_valid": [50, 50], "n_delayed": [5, 10],
                       "sum_delay": [100, 200], "share_delayed": [0.1, 0.2], "mean_delay": [2.0, 4.0]})
    _widget_json(heatmap_hour_weekday(df, "share_delayed"))


# ---------- Zusammenhänge ----------
def _stops(n: int, seed: int = 0) -> pd.DataFrame:
    import numpy as np
    rng = np.random.default_rng(seed)
    prev = rng.integers(-3, 70, n)
    arr = prev + rng.integers(-2, 4, n)
    return pd.DataFrame({
        "hour": rng.integers(0, 24, n), "weekday": rng.integers(1, 8, n), "month": rng.choice(["2025-11", "2025-12"], n),
        "is_holiday": rng.random(n) < 0.05, "station_category": pd.array(rng.choice([1, 3, 6, None], n), dtype="Int8"),
        "is_major": rng.random(n) < 0.2, "train_category": rng.choice(["Fernverkehr", "Regionalverkehr", "S-Bahn"], n),
        "prev_dep_delay": pd.array(np.where(rng.random(n) < 0.05, None, prev), dtype="Int16"),
        "arr_delay": pd.array(arr, dtype="Int16"), "delayed": pd.array(arr >= 6, dtype="boolean")})


def test_mosaic_widths_and_segments():
    from charts import mosaic
    from stats import contingency, prepare_factors
    ct = contingency(prepare_factors(_stops(500)), "train_category")
    fig = mosaic(ct, "Zugkategorie")
    bars = [t for t in fig.data if t.type == "bar"]
    assert sum(len(t.x) for t in bars) == len(ct) * 2
    assert sum(bars[0].width) == pytest.approx(1.0, abs=1e-6) and list(bars[0].width) == list(bars[1].width)


def test_scatter_samples_points_and_adds_mean_line():
    from charts import scatter_prev_delay
    fig = scatter_prev_delay(_stops(30_000))
    assert sum(fig.data[0].customdata) <= 20_000 and fig.data[1].mode == "lines"  # identical pairs are merged
    assert len(fig.data[1].x) == 61  # 1-minute bins 0..60


def test_association_and_woe_bars():
    from charts import GAIN_SCALE, NO_DATA_COLOR, association_bars, woe_bars
    from stats import association_table, prepare_factors, woe_iv
    f = prepare_factors(_stops(2000))
    table = association_table(f)
    fig = association_bars(table, "iv")
    assert len(fig.data[0].y) == 8 and fig.data[0].orientation == "h"
    assert list(fig.data[0].x) == sorted(fig.data[0].x)  # strongest on top
    woe, _ = woe_iv(f["prev_delayed"], f["delayed"])
    colors = dict(zip(woe_bars(woe).data[0].x, woe_bars(woe).data[0].marker.color))
    assert colors["ja"] == GAIN_SCALE[4] and colors["nein"] == GAIN_SCALE[0]
    thin = woe.assign(n=[5] + [500] * (len(woe) - 1))  # a level under MIN_VALID stops is drawn grey
    assert woe_bars(thin).data[0].marker.color[0] == NO_DATA_COLOR


def test_association_charts_survive_widget_serialisation():
    from charts import association_bars, mosaic, scatter_prev_delay, woe_bars
    from stats import association_table, contingency, prepare_factors, woe_iv
    for n in (40, 3000):  # 40 rows: most minute bins of the mean line stay empty (None)
        f = prepare_factors(_stops(n))
        for metric in ("cramers_v", "eta2", "iv"):
            _widget_json(association_bars(association_table(f), metric))
        _widget_json(woe_bars(woe_iv(f["station_category"], f["delayed"])[0]))
        _widget_json(mosaic(contingency(f, "month"), "Monat"))
        _widget_json(scatter_prev_delay(f))


def test_coef_bars_largest_on_top_and_serialisable():
    from charts import GAIN_SCALE, coef_bars
    df = pd.DataFrame({"feature": [f"f{i}" for i in range(25)], "coef": [(-1) ** i * (25 - i) / 10 for i in range(25)],
                       "reference": "ref", "factor": "x"})
    fig = coef_bars(df, top=20)
    assert len(fig.data[0].y) == 20 and fig.data[0].y[-1] == "f0"  # plotly draws the last bar on top
    assert fig.data[0].marker.color[-1] == GAIN_SCALE[4] and fig.data[0].marker.color[-2] == GAIN_SCALE[0]
    _widget_json(fig)


# ---------- Cluster ----------
def _clustered(n: int = 30):
    import numpy as np
    rng = np.random.default_rng(1)
    names = [f"S{i}" for i in range(n)]
    profiles = pd.DataFrame(rng.random((n, 24)) * 0.3, index=names, columns=list(range(24)))
    labels = pd.Series(np.arange(n) % 5, index=names)
    return profiles, labels


def test_cluster_charts():
    from charts import CLUSTER_COLORS, MAP_STYLE, cluster_map, cluster_profiles, pca_scatter
    profiles, labels = _clustered()
    pts = pd.DataFrame({"pc1": range(30), "pc2": range(30), "cluster": labels.to_numpy(), "name": labels.index})
    fig = pca_scatter(pts)
    assert len(fig.data) == 5 and fig.data[4].marker.color == CLUSTER_COLORS[4] and fig.data[4].marker.symbol != fig.data[0].marker.symbol
    prof = cluster_profiles(profiles, labels)
    assert len(prof.data) == 5 and len(prof.data[0].x) == 24
    assert prof.data[4].line.dash == "dash" and prof.data[1].line.dash == "solid"  # cluster 5 is not colour-only
    assert cluster_profiles(profiles, labels, "relativ").layout.yaxis.tickformat == "+.0%"
    geo = pts.assign(lat=51.0, lon=10.0, n_stops=range(1, 31))
    m = cluster_map(geo)
    assert m.data[0].type == "scattermapbox" and m.layout.mapbox.style == MAP_STYLE
    assert {t.name: t.marker.color for t in m.data}["Cluster 2"] == CLUSTER_COLORS[1]  # colour follows the cluster


def test_cluster_charts_survive_widget_serialisation():
    from charts import cluster_map, cluster_profiles, pca_scatter
    profiles, labels = _clustered()
    pts = pd.DataFrame({"pc1": range(30), "pc2": range(30), "cluster": labels.to_numpy(), "name": labels.index})
    _widget_json(pca_scatter(pts))
    _widget_json(cluster_profiles(profiles, labels))
    _widget_json(cluster_profiles(profiles, labels, "relativ"))
    _widget_json(cluster_map(pts.assign(lat=51.0, lon=10.0, n_stops=range(1, 31))))


# ---------- Datenqualität ----------
def _dq_frames():
    dq = pd.DataFrame({"month": ["2026-09", "2026-10"], "n_arr_labels": [100, 200], "n_plan_copy": [1, 8],
                       "n_stale": [2, 8]})
    runs = pd.DataFrame({"run_start": pd.to_datetime(["2026-10-01 00:00", "2026-10-01 06:00", "2026-10-01 17:42"]),
                         "gap_h": [6.0, 11.7, float("nan")]})  # the last run has no next run
    daily = pd.DataFrame({"date": pd.to_datetime(["2026-10-01", "2026-10-02"]), "n_arr_labels": [100, 0],
                          "n_plan_copy": [3, 0], "n_stale": [1, 0]})  # a day without labels must not divide by 0
    return dq, runs, daily


def test_label_charts():
    from charts import bad_labels_daily, collector_gaps, label_source_bars
    dq = pd.DataFrame({"month": ["2026-10"], "n_arr_labels": [100], "n_plan_copy": [4], "n_stale": [4]})
    fig = label_source_bars(dq)
    assert len(fig.data) == 3
    assert abs(fig.data[0].y[0] - 0.92) < 1e-9  # reported = all labels minus plan copies and stale forecasts
    runs = pd.DataFrame({"run_start": pd.to_datetime(["2026-10-01 00:00", "2026-10-01 06:00"]), "gap_h": [6.0, 11.7]})
    gaps = collector_gaps(runs)
    assert gaps.data
    assert sum(len(t.x) for t in gaps.data if "über" in t.name) == 1  # only the 11.7 h gap is highlighted
    _, _, daily = _dq_frames()
    assert len(bad_labels_daily(daily).data) == 2


def test_dq_bars():
    from charts import dq_bars
    df = pd.DataFrame({"month": ["2026-01"], "hours_with_data": [700], "hours_expected": [744]})
    fig = dq_bars(df.assign(missing_hours=df.hours_expected - df.hours_with_data), "missing_hours", "Fehlende Stunden")
    assert fig.data[0].y[0] == 44


def test_dq_charts_survive_widget_serialisation():
    from charts import bad_labels_daily, collector_gaps, dq_bars, label_source_bars
    dq, runs, daily = _dq_frames()
    for fig in [label_source_bars(dq), collector_gaps(runs), bad_labels_daily(daily),
                dq_bars(dq.assign(share=dq.n_stale / dq.n_arr_labels), "share", "Anteil")]:
        _widget_json(fig)
