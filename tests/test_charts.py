import pandas as pd
import plotly.graph_objects as go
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
