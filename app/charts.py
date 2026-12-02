"""One palette and one font for every chart in the app.

Colours were checked with the dataviz skill's validator (2026-11-28, light mode, white surface):
- CATEGORY_COLORS: default categorical slots 1-4; the three rail categories also pass
  all-pairs (maps, scatter). S-Bahn and Bus/SEV are below 3:1 on white, so charts that
  use them carry direct labels or a table view.
- DELAY_SCALE: one hue family (36 deg spread), lightness monotone, light end 2.05:1.
- GAIN_SCALE: diverging blue <-> neutral grey <-> red, arms at equal lightness steps.
"""
import pandas as pd
import plotly.graph_objects as go

from loader import CATEGORIES, DELAY_THRESHOLD, MIN_VALID, MONTH_NAMES, WEEKDAY_LABELS

INK, INK_2, INK_3, RULE = "#1d2733", "#4d5866", "#8691a0", "#d8dde3"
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
