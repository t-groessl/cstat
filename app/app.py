# Zugverspätungen explorieren: Shiny Express app (local run and Shinylive).
# No module docstring here: Express renders a top-level string as a page child,
# which breaks the navbar page (Task 7 lesson).
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from shiny import reactive, render, req
from shiny.types import SilentException
from shiny.express import input, ui

from charts import empty_figure
from loader import CATEGORIES, load_bundle

HERE = Path(__file__).parent
MONTH_NAMES = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
               "September", "Oktober", "November", "Dezember"]
FONTS = "https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,300..800&display=swap"

ui.page_opts(title="Zugverspätungen explorieren", fillable=True, lang="de", id="tabs")
ui.head_content(
    ui.tags.link(rel="preconnect", href="https://fonts.googleapis.com"),
    ui.tags.link(rel="preconnect", href="https://fonts.gstatic.com", crossorigin=""),
    ui.tags.link(rel="stylesheet", href=FONTS),
    ui.include_css(HERE / "www" / "style.css"),
)

bundle = reactive.value(None)


@reactive.effect
async def _load():
    b = await load_bundle()
    bundle.set(b)
    months = b["manifest"]["months"]
    ui.update_selectize("months", choices={m: month_label(m) for m in months}, selected=months)


def month_label(m: str) -> str:
    y, mo = m.split("-")
    return f"{MONTH_NAMES[int(mo) - 1]} {y}"


@reactive.calc
def tables() -> dict:
    return req(bundle())


def _input_or_none(read: Callable[[], object]):
    """An input's value, or None while it is not bound yet (Shiny raises SilentException then)."""
    try:
        return read()
    except SilentException:
        return None


@reactive.calc
def months_selected() -> list[str]:
    """Selected months; all bundle months when nothing is selected (also before the bundle is loaded)."""
    chosen = _input_or_none(input.months)
    return list(chosen) if chosen else list(tables()["manifest"]["months"])


@reactive.calc
def categories_selected() -> list[str]:
    """Selected categories; the three rail categories while the input is not yet bound."""
    chosen = _input_or_none(input.categories)
    return CATEGORIES[:3] if chosen is None else list(chosen)


def figure_or_placeholder(df: pd.DataFrame, build: Callable[[pd.DataFrame], go.Figure]) -> go.Figure:
    """build(df), or the "Keine Daten" placeholder for an empty frame or one without valid stops."""
    if df.empty or ("n_valid" in df.columns and df["n_valid"].sum() == 0):
        return empty_figure()
    return build(df)


with ui.nav_panel("Karte"):
    ui.div(id="map-stage")

for _title in ["Zeitmuster", "Bahnhöfe & Linien", "Zusammenhänge", "Cluster", "Datenqualität", "Über"]:
    with ui.nav_panel(_title):
        ui.p("Folgt.")

ui.nav_spacer()

with ui.nav_control():
    with ui.popover(id="filter_pop", placement="bottom"):
        ui.input_action_button("filter_open", "Filter", class_="filter-btn")
        ui.input_selectize("months", "Monate", choices=[], multiple=True,
                           options={"placeholder": "Alle Monate", "plugins": ["remove_button"]})
        ui.input_checkbox_group("categories", "Zugkategorie", CATEGORIES, selected=CATEGORIES[:3])
        ui.p("Bus/SEV: keine verlässlichen Verspätungsdaten", class_="note")

        @render.text
        def period():
            months = tables()["manifest"]["months"]
            return f"Zeitraum: {month_label(months[0])} – {month_label(months[-1])}"
