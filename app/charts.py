"""One palette and one font for every chart in the app.

Colours were checked with the dataviz skill's validator (2026-11-28, light mode, white surface):
- CATEGORY_COLORS: default categorical slots 1-4; the three rail categories also pass
  all-pairs (maps, scatter). S-Bahn and Bus/SEV are below 3:1 on white, so charts that
  use them carry direct labels or a table view.
- DELAY_SCALE: one hue family (36 deg spread), lightness monotone, light end 2.05:1.
- GAIN_SCALE: diverging blue <-> neutral grey <-> red, arms at equal lightness steps.
"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from loader import CATEGORIES, DELAY_THRESHOLD, MIN_VALID, MONTH_NAMES, WEEKDAY_LABELS
from stats import TARGET_LABELS

INK, INK_2, INK_3, RULE = "#1d2733", "#4d5866", "#8691a0", "#d8dde3"
NO_DATA_COLOR = "#c3c9d0"  # values from fewer than MIN_VALID stops ("zu wenige Daten"), map and charts
FONT_FAMILY = "Archivo, system-ui, sans-serif"

CATEGORY_COLORS: dict[str, str] = dict(zip(CATEGORIES, ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]))
DELAY_SCALE: list[str] = ["#eca760", "#e67a2a", "#d45003", "#b32700", "#831b14"]
GAIN_SCALE: list[str] = ["#0b6396", "#5da1c8", "#ced1d5", "#df784e", "#a13126"]


def base_layout(fig: go.Figure, title: str | None = None) -> go.Figure:
    """House style: plotly_white, Archivo, German number separators, recessive grid."""
    fig.update_layout(
        template="plotly_white",
        font=dict(family=FONT_FAMILY, size=13, color=INK),
        separators=",.",
        dragmode=False,  # drag-zoom swallows swipes on phones; zoom stays available in the toolbar
        modebar=dict(remove=["pan", "select", "lasso", "zoomin", "zoomout", "autoscale"], bgcolor="rgba(0,0,0,0)",
                     color=INK_3, activecolor=INK),
        margin=dict(l=48, r=16, t=48 if title else 16, b=40),
        hoverlabel=dict(font_family=FONT_FAMILY, bgcolor="#ffffff", bordercolor=RULE, font_color=INK),
        legend=dict(font=dict(color=INK_2)),
    )
    if title:
        fig.update_layout(title=dict(text=title, x=0, xanchor="left", font=dict(size=15, color=INK)))
    for axes in (fig.update_xaxes, fig.update_yaxes):
        axes(gridcolor=RULE, linecolor=RULE, tickfont=dict(color=INK_3), title_font=dict(size=13, color=INK_2))
    return fig


def empty_figure(message: str = "Keine Daten für diese Auswahl") -> go.Figure:
    """Placeholder figure for filter combinations without valid stops."""
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                       font=dict(size=14, color=INK_3))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return base_layout(fig)


# ---------- Zeitmuster ----------
VALUE_LABELS: dict[str, str] = {"share_delayed": "Anteil verspätet", "mean_delay": "Ø Verspätung (min)"}
HIST_MIN, HIST_MAX = -5, 120  # minutes; values beyond are collected in the outer bins
BOX_MAX = 60  # minutes; upper end of the boxplot axis


def _tickformat(value: str) -> str:
    return ".0%" if value.startswith("share_") else ",.1f"


def _hoverformat(value: str, ref: str) -> str:
    return f"%{{{ref}:.1%}}" if value.startswith("share_") else f"%{{{ref}:.1f}} min"


def _shown(df: pd.DataFrame, value: str) -> pd.Series:
    """The value column, blank where it rests on fewer than MIN_VALID valid stops."""
    return df[value].where(df["n_valid"] >= MIN_VALID) if "n_valid" in df.columns else df[value]


def _categories(df: pd.DataFrame) -> list[str]:
    return [c for c in CATEGORIES if c in set(df["train_category"])]


def _end_labels(fig: go.Figure, ends: list[tuple[str, object, float]], top: float) -> None:
    """Category names at the line ends; left to legend and hover when two ends are too close to separate.

    top: highest value drawn. The axes start at 0, so 7 % of it is about one line of label text.
    """
    ys = sorted(y for _, _, y in ends)
    if any(b - a < 0.07 * top for a, b in zip(ys, ys[1:])):
        return
    for name, x, y in ends:
        fig.add_annotation(x=x, y=y, text=name, showarrow=False, xanchor="left", xshift=9,
                           font=dict(size=12, color=INK_2))


def _last_point(x: pd.Series, y: pd.Series):
    ok = y.notna()
    return (x[ok].iloc[-1], float(y[ok].iloc[-1])) if ok.any() else None


def _line_layout(fig: go.Figure, value: str, x_title: str) -> go.Figure:
    base_layout(fig)
    fig.update_xaxes(title_text=x_title, showgrid=False)
    fig.update_yaxes(title_text=VALUE_LABELS.get(value, value), tickformat=_tickformat(value), rangemode="tozero")
    # legends wrap at the plot width, so the right margin (end labels, or at least the toolbar) keeps both apart
    fig.update_layout(hovermode="x unified", margin=dict(l=56, r=112 if fig.layout.annotations else 88, t=44, b=44),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"))
    return fig


def heatmap_hour_weekday(df: pd.DataFrame, value: str = "share_delayed") -> go.Figure:
    """Hour x weekday, Monday on top. Colour spans the shown data; thin cells stay blank."""
    d = df.assign(shown=_shown(df, value))
    grid = dict(index=range(1, 8), columns=range(24))
    z = d.pivot(index="weekday", columns="hour", values="shown").reindex(**grid)
    # Empty cells as None, not NaN: the widget sends a 2-D z as nested lists through json.dumps,
    # which rejects NaN and ends the Shiny session (seen at Berlin Ostkreuz).
    z = [[None if pd.isna(v) else float(v) for v in row] for row in z.to_numpy(dtype=float)]
    fig = go.Figure(go.Heatmap(
        z=z, x=list(range(24)), y=WEEKDAY_LABELS, xgap=2, ygap=2, colorscale=DELAY_SCALE,
        colorbar=dict(tickformat=_tickformat(value), thickness=10, outlinewidth=0, tickfont=dict(color=INK_3)),
        hovertemplate=f"%{{y}}, %{{x}} Uhr<br><b>{_hoverformat(value, 'z')}</b><extra></extra>", hoverongaps=False))
    base_layout(fig)
    fig.update_xaxes(title_text="Stunde", tickvals=list(range(0, 24, 3)), showgrid=False, zeroline=False)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    return fig


def line_by_month(df: pd.DataFrame, value: str) -> go.Figure:
    """One line per train category over the selected months (category axis, so skipped months stay skipped)."""
    fig, ends = go.Figure(), []
    months = sorted(df["month"].unique())
    labels = {m: f"{MONTH_NAMES[int(m[5:]) - 1][:3]} {m[2:4]}" for m in months}
    for cat in _categories(df):
        d = df[df["train_category"] == cat].sort_values("month")
        x, y = d["month"].map(labels), _shown(d, value)
        last = _last_point(x, y)
        if not last:  # nothing to draw (Bus/SEV has no arrival times): no legend entry either
            continue
        ends.append((cat, *last))
        fig.add_trace(go.Scatter(
            x=x, y=y, name=cat, mode="lines+markers", connectgaps=False,
            line=dict(color=CATEGORY_COLORS[cat], width=2),
            marker=dict(size=8, color=CATEGORY_COLORS[cat], line=dict(width=2, color="#ffffff")),
            hovertemplate=_hoverformat(value, "y")))
    _end_labels(fig, ends, _shown(df, value).max())
    _line_layout(fig, value, "Monat")
    fig.update_xaxes(type="category", categoryorder="array", categoryarray=list(labels.values()),
                     tickvals=list(labels.values()), ticktext=[v.replace(" ", "<br>") for v in labels.values()],
                     tickangle=0, tickfont_size=11, range=[-0.5, len(labels) - 0.5])
    return fig


def delay_histogram(delays: pd.Series, log_y: bool) -> go.Figure:
    """1-minute bins from HIST_MIN to HIST_MAX, tails collected in the outer bins; binned here, not in the browser."""
    bins = list(range(HIST_MIN, HIST_MAX + 1))
    clipped = pd.to_numeric(delays, errors="coerce").dropna().astype(int).clip(HIST_MIN, HIST_MAX)
    counts = clipped.value_counts().reindex(bins, fill_value=0)
    names = {HIST_MIN: f"{HIST_MIN} min oder früher", HIST_MAX: f"{HIST_MAX} min oder mehr"}
    fig = go.Figure(go.Bar(
        x=bins, y=counts.tolist(), customdata=[names.get(b, f"{b} min") for b in bins],
        marker=dict(color=[DELAY_SCALE[2] if b >= DELAY_THRESHOLD else INK_3 for b in bins], line_width=0),
        hovertemplate="%{customdata}<br><b>%{y:,} Halte</b><extra></extra>"))
    base_layout(fig)
    fig.add_vline(x=DELAY_THRESHOLD - 0.5, line=dict(color=INK, width=1))
    fig.add_annotation(x=DELAY_THRESHOLD - 0.5, y=1, yref="paper", xanchor="left", yanchor="top", xshift=6,
                       showarrow=False, text=f"verspätet ab {DELAY_THRESHOLD} min", font=dict(size=12, color=INK_2))
    ticks = [HIST_MIN, *range(15, HIST_MAX + 1, 15)]
    fig.update_xaxes(title_text="Ankunftsverspätung (min)", showgrid=False, tickvals=[HIST_MIN, 0, *ticks[1:]],
                     ticktext=[f"≤ {HIST_MIN}".replace("-", "−"), "0", *[str(t) for t in ticks[1:-1]], f"≥ {HIST_MAX}"])
    fig.update_yaxes(title_text="Halte (Stichprobe)", tickformat=",d")
    if log_y:
        fig.update_yaxes(type="log", dtick=1)
    fig.update_layout(bargap=0.2, margin=dict(l=64, r=16, t=16, b=44))
    return fig


def boxplot_by_category(df: pd.DataFrame) -> go.Figure:
    """Tukey boxes of arr_delay per train category from precomputed quartiles; outliers are not drawn."""
    fig, low = go.Figure(), 0.0
    for cat in _categories(df):
        a = pd.to_numeric(df.loc[df["train_category"] == cat, "arr_delay"], errors="coerce").dropna().astype(float)
        if a.empty:
            continue
        q1, med, q3 = (float(a.quantile(q)) for q in (0.25, 0.5, 0.75))
        iqr = q3 - q1
        lo, hi = float(a[a >= q1 - 1.5 * iqr].min()), float(a[a <= q3 + 1.5 * iqr].max())
        low = min(low, lo)
        fig.add_trace(go.Box(x=[cat], q1=[q1], median=[med], q3=[q3], lowerfence=[lo], upperfence=[hi], name=cat,
                             width=0.35, line=dict(color=CATEGORY_COLORS[cat], width=2), showlegend=False))
    base_layout(fig)
    fig.add_annotation(x=0, y=1, xref="paper", yref="paper", xanchor="left", yanchor="bottom", showarrow=False,
                       text=f"Achse bis {BOX_MAX} min, Ausreißer nicht gezeichnet", font=dict(size=12, color=INK_2))
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(title_text="Ankunftsverspätung (min)", range=[low - 3, BOX_MAX])
    fig.update_layout(margin=dict(l=56, r=16, t=32, b=36))
    return fig


def daily_line(df: pd.DataFrame, value: str = "share_delayed") -> go.Figure:
    """One line per category over the days, broken where days are missing; national holidays marked on the axis."""
    fig, ends = go.Figure(), []
    d = df.assign(date=pd.to_datetime(df["date"]).astype("datetime64[ns]"), shown=_shown(df, value))
    days = pd.DataFrame({"date": pd.date_range(d["date"].min(), d["date"].max(), freq="D").astype("datetime64[ns]")})
    for cat in _categories(d):
        c = days.merge(d.loc[d["train_category"] == cat, ["date", "shown"]], on="date", how="left")
        last = _last_point(c["date"], c["shown"])
        if not last:
            continue
        ends.append((cat, *last))
        fig.add_trace(go.Scatter(x=c["date"], y=c["shown"], name=cat, mode="lines", connectgaps=False,
                                 line=dict(color=CATEGORY_COLORS[cat], width=2),
                                 hovertemplate=_hoverformat(value, "y")))
    hol = sorted(d.loc[d["is_holiday_national"], "date"].unique())
    fig.add_trace(go.Scatter(x=hol, y=[0] * len(hol), name="Bundesweiter Feiertag", mode="markers", cliponaxis=False,
                             marker=dict(symbol="triangle-up", size=10, color=INK), hovertemplate="ja"))
    _end_labels(fig, ends, d["shown"].max())
    _line_layout(fig, value, "Datum")
    pad = (days["date"].max() - days["date"].min()) * 0.01  # keeps a holiday marker on the first day off the y labels
    fig.update_xaxes(tickformat="%d.%m.%y", hoverformat="%d.%m.%Y",
                     range=[days["date"].min() - pad, days["date"].max() + pad])
    return fig


# ---------- Bahnhöfe & Linien ----------
def station_profile(df: pd.DataFrame, value: str = "share_delayed") -> go.Figure:
    """Hours 0-23 of one station: the value on top, valid stops below (two panels, one shared hour axis)."""
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32], vertical_spacing=0.08)
    fig.add_trace(go.Scatter(x=df["hour"], y=_shown(df, value), mode="lines+markers", connectgaps=False,
                             name=VALUE_LABELS.get(value, value), line=dict(color=DELAY_SCALE[3], width=2),
                             marker=dict(size=8, color=DELAY_SCALE[3], line=dict(width=2, color="#ffffff")),
                             hovertemplate=f"%{{x}} Uhr<br><b>{_hoverformat(value, 'y')}</b><extra></extra>"),
                  row=1, col=1)
    fig.add_trace(go.Bar(x=df["hour"], y=df["n_valid"], name="Halte mit Ankunftszeit", marker=dict(color=INK_3),
                         hovertemplate="%{x} Uhr<br><b>%{y:,} Halte</b><extra></extra>"), row=2, col=1)
    base_layout(fig)
    fig.update_layout(showlegend=False, margin=dict(l=64, r=16, t=16, b=44), bargap=0.2)
    fig.update_yaxes(title_text=VALUE_LABELS.get(value, value), tickformat=_tickformat(value), rangemode="tozero",
                     row=1, col=1)
    fig.update_yaxes(title_text="Halte", tickformat=",d", nticks=3, row=2, col=1)
    fig.update_xaxes(showgrid=False, tickvals=list(range(0, 24, 3)), range=[-0.6, 23.6])
    fig.update_xaxes(title_text="Stunde", row=2, col=1)
    return fig


def station_heatmap(df: pd.DataFrame) -> go.Figure:
    """Hour x weekday of one large station (same chart as in Zeitmuster)."""
    return heatmap_hour_weekday(df, "share_delayed")


def station_mix(df: pd.DataFrame) -> go.Figure:
    """Train categories at one station: stops (left) and share delayed (right), one shared category axis."""
    from plotly.subplots import make_subplots
    cats = _categories(df)[::-1]  # first category on top
    d = df.set_index("train_category").reindex(cats).reset_index()
    colors = [CATEGORY_COLORS[c] for c in cats]
    fig = make_subplots(rows=1, cols=2, shared_yaxes=True, horizontal_spacing=0.12,
                        subplot_titles=("Halte", "Anteil verspätet"))
    fig.add_trace(go.Bar(y=cats, x=d["n_stops"], orientation="h", marker=dict(color=colors), name="Halte",
                         hovertemplate="%{y}<br><b>%{x:,} Halte</b><extra></extra>"), row=1, col=1)
    fig.add_trace(go.Bar(y=cats, x=_shown(d, "share_delayed"), orientation="h", marker=dict(color=colors),
                         name="Anteil verspätet", hovertemplate="%{y}<br><b>%{x:.1%}</b><extra></extra>"), row=1, col=2)
    base_layout(fig)
    fig.update_layout(showlegend=False, margin=dict(l=8, r=16, t=28, b=24), bargap=0.35)
    fig.update_annotations(font=dict(size=12, color=INK_2))
    fig.update_xaxes(tickformat=",d", nticks=3, row=1, col=1)
    fig.update_xaxes(tickformat=".1~%", nticks=3, rangemode="tozero", row=1, col=2)
    # Room for three rows even with fewer categories, so a single category is not one huge bar.
    fig.update_yaxes(showgrid=False, ticksuffix=" ", range=[-0.5, max(len(cats), 3) - 0.5])
    return fig


def route_profile(df: pd.DataFrame) -> go.Figure:
    """Delay along a line: mean per route position, band from median to 90 % quantile; station names on hover."""
    x = df["route_pos"]
    custom = list(zip(df["station_name"], df["n_valid"]))
    band = "rgba(236, 167, 96, 0.35)"  # DELAY_SCALE[0], light
    fig = go.Figure([
        go.Scatter(x=x, y=df["p90_delay"], mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False),
        go.Scatter(x=x, y=df["p50_delay"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor=band,
                   name="Median bis 90-%-Quantil", hoverinfo="skip"),
        go.Scatter(x=x, y=df["mean_delay"], mode="lines+markers", name="Mittlere Verspätung", connectgaps=False,
                   line=dict(color=DELAY_SCALE[3], width=2),
                   marker=dict(size=8, color=DELAY_SCALE[3], line=dict(width=2, color="#ffffff")),
                   customdata=custom,
                   hovertemplate="%{customdata[0]} (Position %{x})<br><b>Ø %{y:.1f} min</b>"
                                 "<br>%{customdata[1]:,} Halte mit Ankunftszeit<extra></extra>"),
    ])
    base_layout(fig)
    fig.update_xaxes(title_text="Position im Laufweg", showgrid=False, dtick=5 if len(df) > 25 else 1)
    fig.update_yaxes(title_text="Ankunftsverspätung (min)", zeroline=True, zerolinecolor=RULE)
    fig.update_layout(margin=dict(l=56, r=88, t=44, b=44),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"))
    return fig


PARCOORDS_LABELS = {"n_stops": "Halte", "mean_delay": "Ø Verspätung (min)", "p50_delay": "Median (min)",
                    "p90_delay": "90-%-Quantil (min)", "share_delayed": "Anteil verspätet",
                    "share_canceled": "Ausfälle", "delay_gain": "Zuwachs im Laufweg (min)"}


def parcoords(df: pd.DataFrame) -> go.Figure:
    """One polyline per line over its key figures, coloured by share delayed; axes can be brushed."""
    fmt = {"n_stops": ",d", "share_delayed": ".0%", "share_canceled": ".0%"}
    dims = [dict(label=PARCOORDS_LABELS[c], values=df[c], tickformat=fmt.get(c, ",.1f")) for c in PARCOORDS_LABELS]
    fig = go.Figure(go.Parcoords(
        dimensions=dims, labelfont=dict(size=12, color=INK_2),
        # INK_2, not INK_3: plotly draws a dark halo around tick text it considers light.
        tickfont=dict(size=11, color=INK_2), rangefont=dict(size=11, color=INK_2),
        line=dict(color=df["share_delayed"], colorscale=DELAY_SCALE, showscale=True,
                  colorbar=dict(tickformat=".0%", thickness=10, outlinewidth=0, tickfont=dict(color=INK_3)))))
    base_layout(fig)
    fig.update_layout(margin=dict(l=56, r=72, t=80, b=24))  # t: room for the toolbar above the axis labels
    return fig


# ---------- Zusammenhänge ----------
ASSOC_METRICS = {"cramers_v": "Cramér's V", "eta2": "η² (Korrelationsverhältnis)", "iv": "Information Value"}
SCATTER_POINTS = 20_000
SCATTER_X, SCATTER_Y = (-10, 60), (-10, 90)  # minutes; points beyond are not drawn


def association_bars(df: pd.DataFrame, metric: str, highlight: str | None = None) -> go.Figure:
    """One bar per factor, strongest on top, value at the bar end; the factor shown on the right is darker."""
    d = df.sort_values(metric, kind="stable")
    x = d[metric].astype(float).to_numpy()
    fig = go.Figure(go.Bar(
        x=x, y=d["label"], orientation="h", text=[f"{v:.3f}".replace(".", ",") for v in x], textposition="outside",
        textfont=dict(color=INK_2, size=12), cliponaxis=False,
        marker=dict(color=[INK if f == highlight else INK_3 for f in d["factor"]], line_width=0),
        customdata=d[["cramers_v", "eta2", "iv"]].astype(float).round(4).to_numpy().tolist(),
        hovertemplate="%{y}<br>Cramér's V %{customdata[0]:.3f}<br>η² %{customdata[1]:.4f}"
                      "<br>IV %{customdata[2]:.3f}<extra></extra>"))
    base_layout(fig)
    fig.update_xaxes(title_text=ASSOC_METRICS[metric], range=[0, max(float(x.max()), 1e-9) * 1.18], showgrid=False,
                     showticklabels=False, zeroline=False)
    fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=INK_2))
    fig.update_layout(bargap=0.35, margin=dict(l=8, r=16, t=8, b=40))
    return fig


def woe_bars(df: pd.DataFrame) -> go.Figure:
    """Weight of evidence per level: red above 0 (delayed more often than overall), blue below.

    Levels with fewer than MIN_VALID stops are drawn grey; their WoE rests on almost nothing."""
    thin = df["n"] < MIN_VALID
    colors = [NO_DATA_COLOR if t else (GAIN_SCALE[4] if w > 0 else GAIN_SCALE[0]) for t, w in zip(thin, df["woe"])]
    fig = go.Figure(go.Bar(
        x=df["level"].astype(str), y=df["woe"].astype(float).to_numpy(), marker=dict(color=colors, line_width=0),
        customdata=list(zip(df["n"].astype(int), df["share_delayed"].astype(float))),
        hovertemplate="%{x}<br><b>WoE %{y:.2f}</b><br>%{customdata[1]:.1%} verspätet"
                      "<br>%{customdata[0]:,} Halte (Stichprobe)<extra></extra>"))
    base_layout(fig)
    fig.update_xaxes(type="category", showgrid=False)
    fig.update_yaxes(title_text="Weight of Evidence", zeroline=True, zerolinecolor=INK_3, zerolinewidth=1)
    fig.update_layout(bargap=0.3, margin=dict(l=56, r=16, t=16, b=44))
    return fig


def coef_bars(df: pd.DataFrame, top: int = 20) -> go.Figure:
    """Logistic-regression coefficients (model.coefficients), largest |coef| on top: red raises the odds of delay,
    blue lowers them. Hover gives the reference level and the odds ratio."""
    d = df.head(top).iloc[::-1]
    x = d["coef"].astype(float).to_numpy()
    odds = [f"×{v:.2f}".replace(".", ",") for v in np.exp(x)]
    fig = go.Figure(go.Bar(
        x=x, y=d["feature"], orientation="h", marker=dict(color=[GAIN_SCALE[4] if v > 0 else GAIN_SCALE[0] for v in x],
                                                         line_width=0),
        customdata=list(zip(d["reference"].astype(str), odds)),
        hovertemplate="%{y}<br><b>%{x:+.2f}</b> (Log-Odds)<br>Chance verspätet %{customdata[1]}"
                      "<br>gegenüber: %{customdata[0]}<extra></extra>"))
    base_layout(fig)
    fig.update_xaxes(title_text="Koeffizient (Log-Odds gegenüber der Referenz)", zeroline=True, zerolinecolor=INK_3,
                     zerolinewidth=1)
    fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=INK_2))
    fig.update_layout(bargap=0.3, margin=dict(l=8, r=16, t=8, b=44))
    return fig


def _spaced_ticks(centers: list[float], labels: list[str], width_px: int = 520) -> list[str]:
    """Tick texts for bars of varying width; a label that would run into the previous shown one stays empty."""
    out, last = [], None
    for c, lab in zip(centers, labels):
        if last is not None and (c - last[0]) * width_px < (len(lab) + len(last[1])) * 3.6 + 8:
            out.append("")
            continue
        out.append(lab)
        last = (c, lab)
    return out


def mosaic(ct: pd.DataFrame, x_label: str) -> go.Figure:
    """Variable-width stacked bars: width = level's share of the stops, segments = delayed / not delayed."""
    late, ok = TARGET_LABELS[True], TARGET_LABELS[False]
    total = ct[late] + ct[ok]
    width = (total / total.sum()).to_numpy(dtype=float)
    left = width.cumsum() - width
    centers = (left + width / 2).tolist()
    share = (ct[late] / total).to_numpy(dtype=float)
    levels = [str(i) for i in ct.index]
    custom = [[lv, int(n), float(w)] for lv, n, w in zip(levels, total, width)]
    gap = dict(color="#ffffff", width=2)  # surface gap between the tiles
    fig = go.Figure([
        go.Bar(x=centers, y=share, width=width, name=late, marker=dict(color=DELAY_SCALE[3], line=gap),
               customdata=custom, hovertemplate="%{customdata[0]}<br><b>%{y:.1%} verspätet</b><br>%{customdata[1]:,} "
                                                "Halte (%{customdata[2]:.1%} der Stichprobe)<extra></extra>"),
        go.Bar(x=centers, y=1 - share, width=width, name=ok, marker=dict(color=GAIN_SCALE[2], line=gap),
               customdata=custom, hovertemplate="%{customdata[0]}<br><b>%{y:.1%} nicht verspätet</b><br>"
                                                "%{customdata[1]:,} Halte<extra></extra>"),
    ])
    base_layout(fig)
    overall = float(ct[late].sum() / total.sum())
    fig.add_hline(y=overall, line=dict(color=INK, width=1, dash="dot"))
    fig.add_annotation(x=1, y=overall, xref="paper", xanchor="left", yanchor="middle", showarrow=False, xshift=4,
                       text=f"Ø {overall:.0%}".replace(".", ","), font=dict(size=12, color=INK_2))
    fig.update_xaxes(range=[0, 1], tickvals=centers, ticktext=_spaced_ticks(centers, levels), tickangle=0,
                     showgrid=False, title_text=f"{x_label} (Breite: Anteil an der Stichprobe)",
                     tickfont=dict(color=INK_2))
    fig.update_yaxes(range=[0, 1], tickformat=".0%", showgrid=False, title_text="Anteil")
    fig.update_layout(barmode="stack", bargap=0, margin=dict(l=56, r=48, t=36, b=48),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container",
                                  traceorder="normal"))
    return fig


def scatter_prev_delay(df: pd.DataFrame) -> go.Figure:
    """Departure delay at the previous stop vs arrival delay here, with the mean per 1-minute bin 0-60.

    Up to SCATTER_POINTS sampled stops are drawn; identical minute pairs are drawn once, with the
    opacity that stacked points at 0.2 would reach, so the page carries far fewer marks."""
    d = pd.DataFrame({"x": pd.to_numeric(df["prev_dep_delay"], errors="coerce"),
                      "y": pd.to_numeric(df["arr_delay"], errors="coerce")}).dropna()
    pts = d.sample(min(len(d), SCATTER_POINTS), random_state=0)
    pts = pts[pts["x"].between(*SCATTER_X) & pts["y"].between(*SCATTER_Y)]
    pairs = pts.groupby(["x", "y"]).size().rename("k").reset_index()
    bins = list(range(0, 61))
    mean = d[d["x"].between(0, 60)].groupby("x")["y"].agg(["mean", "count"]).reindex(bins)
    mean_y = [None if pd.isna(m) or c < MIN_VALID else round(float(m), 2) for m, c in zip(mean["mean"], mean["count"])]
    fig = go.Figure([
        go.Scatter(x=pairs["x"].to_numpy(float), y=pairs["y"].to_numpy(float), mode="markers",
                   name="Halte (Stichprobe)", customdata=pairs["k"].astype(int).tolist(),
                   marker=dict(size=8, color=INK_2, opacity=(1 - 0.8 ** pairs["k"]).round(3).tolist(), line_width=0),
                   hovertemplate="vorher %{x} min, hier %{y} min<br>%{customdata:,} Halte<extra></extra>"),
        go.Scatter(x=bins, y=mean_y, mode="lines", name="Mittelwert je Minute", connectgaps=False,
                   line=dict(color=DELAY_SCALE[3], width=2),
                   hovertemplate="vorher %{x} min<br><b>hier Ø %{y:.1f} min</b><extra></extra>"),
    ])
    base_layout(fig)
    lo, hi = max(SCATTER_X[0], SCATTER_Y[0]), min(SCATTER_X[1], SCATTER_Y[1])
    fig.add_shape(type="line", x0=lo, y0=lo, x1=hi, y1=hi, line=dict(color=INK_3, width=1, dash="dot"))
    fig.add_annotation(x=hi, y=hi, text="gleich", showarrow=False, xanchor="left", xshift=4,
                       font=dict(size=12, color=INK_2))
    fig.update_xaxes(title_text="Abfahrtsverspätung am vorherigen Halt (min)", range=[SCATTER_X[0] - 1, SCATTER_X[1] + 4],
                     zeroline=False)
    fig.update_yaxes(title_text="Ankunftsverspätung (min)", range=[SCATTER_Y[0] - 2, SCATTER_Y[1] + 2], zeroline=False)
    fig.update_layout(margin=dict(l=56, r=16, t=44, b=44),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"))
    return fig


# ---------- Cluster ----------
# Clusters are identities that can sit next to any other one (scatter, map), so the palette is checked
# all-pairs: slots 1, 3, 4 and 6 of the default palette pass (validator 2026-12-02); no set of six slots
# does. A fifth cluster (slot 5) is in the CVD 6-8 band against aqua, so it also gets its own marker symbol
# (scatter) and a dashed line (profiles); on the map it relies on hover and the summary table.
CLUSTER_COLORS: list[str] = ["#2a78d6", "#1baf7a", "#eda100", "#008300", "#e87ba4"]
CLUSTER_SYMBOLS: list[str] = ["circle", "square", "diamond", "triangle-up", "cross"]
CLUSTER_DASH: list[str] = ["solid", "solid", "solid", "solid", "dash"]
MAP_CENTER = dict(lat=51.1, lon=10.4)
MAP_STYLE = "https://tiles.openfreemap.org/styles/positron"  # same background as the Karte tab, no key


def cluster_name(c: int) -> str:
    return f"Cluster {int(c) + 1}"


def pca_scatter(df: pd.DataFrame) -> go.Figure:
    """Stations in the plane of the first two principal components, one trace per cluster."""
    fig = go.Figure()
    for c in sorted(df["cluster"].unique()):
        d = df[df["cluster"] == c]
        fig.add_trace(go.Scatter(
            x=d["pc1"].to_numpy(float), y=d["pc2"].to_numpy(float), mode="markers", name=cluster_name(c),
            text=d["name"].astype(str).tolist(),
            marker=dict(size=8, color=CLUSTER_COLORS[c], symbol=CLUSTER_SYMBOLS[c], opacity=0.75,
                        line=dict(width=1, color="#ffffff")),
            hovertemplate=f"%{{text}}<br>{cluster_name(c)}<extra></extra>"))
    base_layout(fig)
    fig.update_xaxes(title_text="Hauptkomponente 1", zeroline=False)
    fig.update_yaxes(title_text="Hauptkomponente 2", zeroline=False)
    fig.update_layout(margin=dict(l=56, r=16, t=44, b=44),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"))
    return fig


def cluster_profiles(profiles: pd.DataFrame, labels: pd.Series, mode: str = "absolut") -> go.Figure:
    """Mean profile over the day per cluster; names at the line ends when they do not collide."""
    fig, ends = go.Figure(), []
    relative = mode == "relativ"
    hours = list(range(24))
    for c in sorted(labels.unique()):
        members = profiles[labels.reindex(profiles.index) == c]
        mean = members.mean(axis=0).reindex(hours).to_numpy(float)
        name = cluster_name(c)
        ends.append((name, 23, float(mean[-1])))
        fig.add_trace(go.Scatter(
            x=hours, y=mean, mode="lines", name=name,
            line=dict(color=CLUSTER_COLORS[c], width=2, dash=CLUSTER_DASH[c]),
            hovertemplate=f"{name}, %{{x}} Uhr<br><b>%{{y:{'+.1%' if relative else '.1%'}}}</b><extra></extra>"))
    top = max(abs(v) for t in fig.data for v in t.y)
    _end_labels(fig, ends, top if not relative else 2 * top)
    base_layout(fig)
    fig.update_xaxes(title_text="Stunde", tickvals=list(range(0, 24, 3)), showgrid=False, range=[-0.5, 23.5])
    if relative:
        fig.update_yaxes(title_text="Abweichung vom Bahnhofsmittel", tickformat="+.0%", zeroline=True,
                         zerolinecolor=INK_3)
    else:
        fig.update_yaxes(title_text="Anteil verspätet", tickformat=".0%", rangemode="tozero")
    fig.update_layout(hovermode="x unified", margin=dict(l=64, r=88, t=44, b=44),
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"))
    return fig


def cluster_map(df: pd.DataFrame) -> go.Figure:
    """Stations on a plotly map (OpenFreeMap positron; carto-positron now draws an API-key watermark), colour = cluster, size = stops."""
    import plotly.express as px
    d = df.assign(Cluster=df["cluster"].map(cluster_name))
    names = [cluster_name(c) for c in sorted(df["cluster"].unique())]
    fig = px.scatter_mapbox(
        d, lat="lat", lon="lon", color="Cluster", size="n_stops", size_max=14, zoom=5, center=MAP_CENTER,
        hover_name="name", hover_data={"Cluster": True, "n_stops": ":,", "lat": False, "lon": False},
        labels={"n_stops": "Halte"}, mapbox_style=MAP_STYLE, category_orders={"Cluster": names},
        color_discrete_map={cluster_name(c): CLUSTER_COLORS[c] for c in range(len(CLUSTER_COLORS))})
    fig.update_traces(marker_sizemin=3)
    base_layout(fig)
    fig.update_layout(dragmode="pan", margin=dict(l=0, r=0, t=0, b=0),  # a map is panned; zoom by wheel
                      legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", bgcolor="rgba(255,255,255,0.85)",
                                  title_text=""))
    return fig


# ---------- Datenqualität ----------
# Label sources: three entities of their own on a tab without train categories, so slots 3, 7 and 2 (aqua and
# orange are also S-Bahn and Regionalverkehr elsewhere, as the Cluster tab reuses slots too). Validator 2026-12-02, light,
# all pairs: worst CVD ΔE 9.2 (orange-aqua, deutan), normal-vision floor 27.6; aqua is 2.7:1 on white, so the
# charts carry a legend, hover and the month table. Plan copy and stale forecast keep these colours in both charts.
LABEL_SOURCES: dict[str, str] = {"reported": "gemeldet", "stale": "veraltete Prognose", "plan_copy": "Plankopie (Verspätung 0)"}
LABEL_COLORS: dict[str, str] = {"reported": "#1baf7a", "stale": "#6250d6", "plan_copy": "#eb6834"}
GAP_COLOR = DELAY_SCALE[3]


def _month_short(m: str) -> str:
    """"2026-03" -> "Mär 26"."""
    return f"{MONTH_NAMES[int(m[5:]) - 1][:3]} {m[2:4]}"


def _none(s: pd.Series) -> list:
    """Values as a list with None for NaN (json.dumps in the widget comm rejects NaN)."""
    return [None if pd.isna(v) else float(v) for v in s]


def _top_legend(fig: go.Figure) -> None:
    fig.update_layout(legend=dict(orientation="h", x=0, y=1, xanchor="left", yanchor="top", yref="container"),
                      margin=dict(l=56, r=16, t=44, b=40))


def dq_bars(df: pd.DataFrame, value: str, title: str) -> go.Figure:
    """One bar per month for a data-quality column; shares (share_*) as percent."""
    share = value.startswith("share_")
    fig = go.Figure(go.Bar(  # month on two lines: twelve labels fit a third of the page without turning
        x=df["month"].map(lambda m: _month_short(m).replace(" ", "<br>")), y=_none(df[value]), name=title,
        marker=dict(color=INK_2), customdata=df["month"].map(_month_short),
        hovertemplate=f"%{{customdata}}<br><b>%{{y:{'.1%' if share else ',.0f'}}}</b><extra></extra>"))
    base_layout(fig)
    fig.update_layout(showlegend=False, bargap=0.25, margin=dict(l=56, r=16, t=16, b=48))
    fig.update_xaxes(showgrid=False, tickangle=0)
    fig.update_yaxes(title_text=title, tickformat=".1~%" if share else ",~f", rangemode="tozero")
    return fig


def label_source_bars(df: pd.DataFrame) -> go.Figure:
    """Per month, the arrival labels split into reported, stale forecast and plan copy (stacked, 0-100 %)."""
    n = df["n_arr_labels"].where(df["n_arr_labels"] > 0)
    parts = {"reported": df["n_arr_labels"] - df["n_plan_copy"] - df["n_stale"],
             "stale": df["n_stale"], "plan_copy": df["n_plan_copy"]}
    x = df["month"].map(_month_short)
    fig = go.Figure()
    for key, count in parts.items():
        fig.add_trace(go.Bar(
            x=x, y=_none(count / n), name=LABEL_SOURCES[key], customdata=count,
            marker=dict(color=LABEL_COLORS[key], line=dict(color="#ffffff", width=1)),
            hovertemplate=f"%{{x}}: {LABEL_SOURCES[key]}<br><b>%{{y:.1%}}</b> (%{{customdata:,}} Halte)<extra></extra>"))
    base_layout(fig)
    _top_legend(fig)
    fig.update_layout(barmode="stack", bargap=0.25, legend_traceorder="normal")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(title_text="Anteil der Ankunftsangaben", tickformat=".0%", range=[0, 1])
    return fig


def _window(fig: go.Figure, window: tuple | None) -> None:
    if window is not None:
        fig.update_xaxes(range=[f"{pd.Timestamp(t):%Y-%m-%d %H:%M}" for t in window])  # strings: no local-time shift


def collector_gaps(df: pd.DataFrame, window: tuple | None = None, limit_h: float = 7) -> go.Figure:
    """Hours from each collector run to the next; runs over limit_h larger, red and diamond-shaped."""
    # times as strings: the widget comm would add the server's UTC offset to naive datetimes
    d = df.dropna(subset=["gap_h"]).assign(run_start=lambda x: pd.to_datetime(x["run_start"]).dt.strftime("%Y-%m-%d %H:%M"))
    over = d["gap_h"] > limit_h
    fig = go.Figure()
    for part, name, marker in [
        (d[~over], f"Abstand bis {limit_h:g} h", dict(size=5, color=INK_3)),
        (d[over], f"Lücke über {limit_h:g} h", dict(size=9, color=GAP_COLOR, symbol="diamond",
                                                     line=dict(width=1, color="#ffffff"))),
    ]:
        fig.add_trace(go.Scatter(x=part["run_start"], y=part["gap_h"].tolist(), name=name, mode="markers", marker=marker,
                                 hovertemplate="Lauf %{x|%d.%m.%Y %H:%M}<br><b>%{y:.1f} h</b> bis zum nächsten"
                                               "<extra></extra>"))
    if len(d):  # the planned rhythm as a legend entry; a label on the line would sit among the points
        ends = list(window) if window is not None else [d["run_start"].min(), d["run_start"].max()]
        ends = [e if isinstance(e, str) else f"{pd.Timestamp(e):%Y-%m-%d %H:%M}" for e in ends]
        fig.add_trace(go.Scatter(x=ends, y=[6, 6], name="geplant: alle 6 h", mode="lines", hoverinfo="skip",
                                 line=dict(color=INK_2, width=1.5, dash="dash")))
    base_layout(fig)
    _top_legend(fig)
    fig.update_xaxes(type="date", tickformat="%d.%m.%y", hoverformat="%d.%m.%Y", showgrid=False)
    fig.update_yaxes(title_text="Stunden bis zum nächsten Lauf", rangemode="tozero")
    _window(fig, window)
    return fig


def bad_labels_daily(df: pd.DataFrame, window: tuple | None = None) -> go.Figure:
    """Daily share of plan copies and stale forecasts among arrival labels (stacked areas); worst day marked."""
    d = df.assign(date=pd.to_datetime(df["date"]))
    n = d["n_arr_labels"].where(d["n_arr_labels"] > 0)
    fig = go.Figure()
    for key in ["stale", "plan_copy"]:
        col = "n_stale" if key == "stale" else "n_plan_copy"
        fig.add_trace(go.Scatter(
            x=d["date"].dt.strftime("%Y-%m-%d"), y=_none(d[col] / n), name=LABEL_SOURCES[key], mode="lines", stackgroup="bad",
            line=dict(color=LABEL_COLORS[key], width=1.5), fillcolor=LABEL_COLORS[key],
            hovertemplate=f"{LABEL_SOURCES[key]}: <b>%{{y:.1%}}</b><extra></extra>"))
    bad = (d["n_plan_copy"] + d["n_stale"]) / n
    if bad.notna().any():
        i = bad.idxmax()
        fig.add_annotation(x=f"{d.loc[i, 'date']:%Y-%m-%d}", y=float(bad[i]), text=f"{d.loc[i, 'date']:%d.%m.}: {bad[i]:.0%}",
                           showarrow=True, arrowhead=0, arrowcolor=INK_3, ax=-48, ay=-6,
                           font=dict(size=12, color=INK_2))
    base_layout(fig)
    _top_legend(fig)
    fig.update_layout(hovermode="x unified", legend_traceorder="normal")
    fig.update_xaxes(type="date", tickformat="%d.%m.%y", hoverformat="%d.%m.%Y", showgrid=False)
    fig.update_yaxes(title_text="Anteil nicht gemeldet", tickformat=".0%", rangemode="tozero")
    _window(fig, window)
    return fig
