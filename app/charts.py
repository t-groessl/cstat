"""One palette and one font for every chart in the app.

Colours were checked with the dataviz skill's validator (2026-11-28, light mode, white surface):
- CATEGORY_COLORS: default categorical slots 1-4; the three rail categories also pass
  all-pairs (maps, scatter). S-Bahn and Bus/SEV are below 3:1 on white, so charts that
  use them carry direct labels or a table view.
- DELAY_SCALE: one hue family (36 deg spread), lightness monotone, light end 2.05:1.
- GAIN_SCALE: diverging blue <-> neutral grey <-> red, arms at equal lightness steps.
"""
import plotly.graph_objects as go

from loader import CATEGORIES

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
        margin=dict(l=48, r=16, t=48 if title else 16, b=40),
        hoverlabel=dict(font_family=FONT_FAMILY, bgcolor="#ffffff", bordercolor=RULE, font_color=INK),
        legend=dict(font=dict(color=INK_2)),
    )
    if title:
        fig.update_layout(title=dict(text=title, x=0, xanchor="left", font=dict(size=15, color=INK)))
    fig.update_xaxes(gridcolor=RULE, linecolor=RULE, tickfont=dict(color=INK_3))
    fig.update_yaxes(gridcolor=RULE, linecolor=RULE, tickfont=dict(color=INK_3))
    return fig


def empty_figure(message: str = "Keine Daten für diese Auswahl") -> go.Figure:
    """Placeholder figure for filter combinations without valid stops."""
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                       font=dict(size=14, color=INK_3))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return base_layout(fig)
