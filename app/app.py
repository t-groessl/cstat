# Zugverspätungen explorieren: Shiny Express app (local run and Shinylive).
# No module docstring here: Express renders a top-level string as a page child,
# which breaks the navbar page (Task 7 lesson).
import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from shiny import reactive, render, req
from shiny.types import SilentException
from shiny.express import app_opts, input, session, ui
from shinywidgets import render_widget

from charts import (ASSOC_METRICS, DELAY_SCALE, GAIN_SCALE, RULE, SCATTER_POINTS, SCATTER_X, SCATTER_Y, VALUE_LABELS,
                    association_bars, bad_labels_daily, boxplot_by_category, cluster_map, cluster_name,
                    cluster_profiles, collector_gaps, daily_line, delay_histogram, dq_bars, empty_figure,
                    heatmap_hour_weekday, label_source_bars, line_by_month, mosaic, parcoords, pca_scatter,
                    route_profile, scatter_prev_delay, station_heatmap, station_mix, station_profile, woe_bars,
                    coef_bars)
from cluster import cluster_stations, cluster_summary, ensure_sklearn, order_by_share, pca_2d, profile_matrix
from loader import (CATEGORIES, DELAY_THRESHOLD, MIN_VALID, WEEKDAY_LABELS, filter_frame, fmt_min, fmt_pct, kpis,
                    load_bundle, month_label, period_label, ratios)
from mapdata import (GAIN_STOPS, MAP_STOPS, MIN_GAIN, NO_DATA_COLOR, card_data, hours_payload,
                     physical_stations, share_color, station_hours, station_points, stations_payload,
                     stretch_payload)
from model import MAX_ROWS, PREV, PREV_CAP, PREV_LABEL, PREV_STEP, coefficients, fit_model, predict_one
from profiles import (line_choices, line_route, line_table, station_choices, station_hour_profile, station_names,
                      station_ranking, station_rows)
from quality import GAP_LIMIT_H, label_facts, quality_table, unmatched_stations, worst_days
from stats import FACTORS, HOUR_BANDS, association_table, contingency, prepare_factors, woe_iv

HERE = Path(__file__).parent
FONTS = "https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,300..800&display=swap"
MAP_CONFIG = {"scale": DELAY_SCALE, "stops": MAP_STOPS, "grey": NO_DATA_COLOR,
              "gain_scale": GAIN_SCALE, "gain_stops": GAIN_STOPS}
PROFILE_TAB = "Bahnhöfe & Linien"
# Shiny's single selectize ignores typing while an item is picked (Backspace first). With 5,400 stations
# the picker must be searchable right away: the first typed character clears the box without telling
# Shiny, and leaving it without a new pick puts the old item back.
TYPE_TO_SEARCH = ui.js_eval("""function () {
  const s = this;
  let kept = null;
  s.$control[0].addEventListener("keydown", (e) => {
    if (s.isFull() && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      kept = s.getValue();
      s.clear(true);
    }
  }, true);
  s.on("blur", () => { if (kept !== null && !s.getValue()) s.setValue(kept, true); kept = null; });
  s.on("item_add", () => { kept = null; });
}""")

app_opts(static_assets=HERE / "www")
ui.page_opts(title="Zugverspätungen explorieren", fillable=True, lang="de", id="tabs")
ui.head_content(
    ui.tags.link(rel="preconnect", href="https://fonts.googleapis.com"),
    ui.tags.link(rel="preconnect", href="https://fonts.gstatic.com", crossorigin=""),
    ui.tags.link(rel="stylesheet", href=FONTS),
    # MapLibre GL JS 4.7.1, vendored (Task 7 ruling): works offline and in Shinylive without a CDN.
    ui.tags.link(rel="stylesheet", href="maplibre-gl.css"),
    ui.tags.script(src="maplibre-gl.js"),
    ui.include_css(HERE / "www" / "style.css"),
    ui.include_js(HERE / "www" / "widgets.js", method="inline"),
)

bundle = reactive.value(None)
selected_station = reactive.value(None)  # station_id shown in the map card


@reactive.effect
async def _load():
    try:
        b = await load_bundle()
    except Exception as e:  # e.g. a data file lost three times on a cold load in the browser
        detail = str(e) if isinstance(e, RuntimeError) else "Die Daten konnten nicht geladen werden."
        ui.modal_show(ui.modal(
            ui.p(detail), ui.p("Meist hilft es, die Seite neu zu laden."),
            title="Daten nicht geladen", easy_close=False,
            footer=ui.tags.button("Seite neu laden", type="button", class_="btn btn-primary",
                                  onclick="window.top.location.reload()")))
        return
    bundle.set(b)
    months = b["manifest"]["months"]
    ui.update_selectize("months", choices={m: month_label(m) for m in months}, selected=months)
    choices = station_choices(b["stations"])
    ui.update_selectize("station", choices=choices, selected=next(iter(choices)))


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
def months_filtered() -> bool:
    return set(months_selected()) != set(tables()["manifest"]["months"])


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


# ---------- Karte: data ----------
@reactive.calc
def month_type() -> pd.DataFrame:
    return filter_frame(tables()["agg_station_month_type"], months_selected(), categories_selected())


@reactive.calc
def map_points() -> pd.DataFrame:
    return station_points(tables()["stations"], month_type())


@reactive.calc
def map_hours() -> pd.DataFrame:
    """Hourly values over the whole window: the hour table respects categories, not months."""
    return station_hours(tables()["stations"], filter_frame(tables()["agg_station_hour_type"], None,
                                                            categories_selected()))


@reactive.effect
async def _send_stations():
    await session.send_custom_message("map-stations", stations_payload(map_points(), months_filtered()))


@reactive.effect
async def _send_stretches():
    """Stretches between neighbouring stations under the month and category filter."""
    s = filter_frame(tables()["agg_stretch"], months_selected(), categories_selected())
    await session.send_custom_message("map-stretches", stretch_payload(tables()["stations"], s))


@reactive.effect
async def _send_hours():
    await session.send_custom_message("map-hours", hours_payload(tables()["stations"], map_hours()))


@reactive.effect
@reactive.event(input.map_station)
def _pick_station():
    selected_station.set(input.map_station())


@reactive.effect
@reactive.event(input.close_card)
def _close_card():
    selected_station.set(None)


@reactive.effect
def _drop_vanished_station():
    """A filter change can remove the selected station from the map; then the card goes back to empty."""
    sid = selected_station()
    if sid is not None and sid not in set(map_points()["station_id"]):
        selected_station.set(None)


@reactive.effect
async def _highlight():
    await session.send_custom_message("map-select", {"id": selected_station()})


@reactive.effect
@reactive.event(input.open_profile)
def _open_profile():
    # The picker is set here, in the click event, so opening the same station again after picking
    # another one in the tab still switches back (a reactive.value would not fire on an equal value).
    if selected_station() is not None:
        ui.update_selectize("station", selected=selected_station())
        ui.update_navs("tabs", selected=PROFILE_TAB)


# ---------- Karte: page ----------
def _ctl(name: str, **attrs) -> dict:
    """Attributes for a map control: data-map (read by map.js), no id, so Shiny leaves it unbound."""
    return {"data-map": name, **attrs}


def _seg(name: str, options: list[tuple[str, str]], **attrs):
    buttons = [ui.tags.button(label, type="button", class_="on" if k == 0 else None, **{"data-v": v})
               for k, (v, label) in enumerate(options)]
    return ui.div(*buttons, class_="seg", **_ctl(name, **attrs))


def _fact(value: str, label: str):
    return ui.div(ui.tags.b(value, class_="num"), ui.span(label))


with ui.nav_panel("Karte"):
    with ui.div(id="map-stage"):
        ui.div(id="map", **{"data-config": json.dumps(MAP_CONFIG)})
        with ui.div(class_="map-grid"):
            with ui.div(id="map-layers", class_="map-panel"):
                with ui.div(class_="group"):
                    ui.h3("Was die Karte zeigt")
                    ui.p("An welchen Bahnhöfen Züge verspätet ankommen und auf welchen Strecken sich Verspätung "
                         "aufbaut.", class_="note map-intro")
                    ui.tags.label(ui.tags.input(type="checkbox", checked="", **_ctl("lyr-st")), "Bahnhöfe",
                                  class_="lyr")
                    with ui.div(class_="sub"):
                        _seg("scope", [("major", "Große Bahnhöfe"), ("all", "Alle")])
                    ui.tags.label(ui.tags.input(type="checkbox", **_ctl("lyr-str")), "Strecken: wo Verspätung entsteht",
                                  class_="lyr")
                    with ui.div(class_="sub", hidden="", **_ctl("str-legend")):
                        ui.div(class_="ramp", style=f"background:linear-gradient(90deg,{','.join(GAIN_SCALE)})")
                        ui.div(ui.span("holt auf"), ui.span("±0"), ui.span("+3 min"), class_="ramp-lab")
                        ui.div("Wie sich die Verspätung zwischen zwei Nachbarhalten im Mittel ändert "
                               "(Ankunft minus Abfahrt am Halt davor; die Zeit am Bahnhof zählt nicht mit). "
                               f"Nur gemeldete Werte, ab {MIN_GAIN} Fahrten.", class_="note")
                    ui.tags.label(ui.tags.input(type="checkbox", **_ctl("lyr-heat")), "Dichte", class_="lyr")
                    with ui.div(class_="sub"):
                        _seg("dens", [("traffic", "Verkehr"), ("hot", "Verspätungs-Hotspots")], hidden="")
                with ui.div(class_="group"):
                    ui.h3("Farbe der Bahnhöfe")
                    ui.tags.select(
                        ui.tags.option(f"Anteil verspätet (ab {DELAY_THRESHOLD} min)", value="share"),
                        ui.tags.option("Durchschnittliche Verspätung", value="mean"),
                        ui.tags.option("Anteil ausgefallen", value="canc"),
                        class_="form-select form-select-sm", **_ctl("color"))
                    ui.div(class_="ramp", **_ctl("ramp"))
                    ui.div(class_="ramp-lab", **_ctl("ramp-lab"))
                    ui.div(ui.tags.i(class_="swatch", style=f"background:{NO_DATA_COLOR}"),
                           "zu wenige Daten (unter 20 Halte)", class_="note no-data")

            with ui.div(id="map-kpi", class_="map-panel"):

                @render.ui
                def map_kpis():
                    k = kpis(month_type())
                    period = period_label(months_selected(), tables()["manifest"]["months"])
                    return ui.TagList(
                        ui.div(_fact(fmt_pct(k["share_punctual"]), "pünktlich"),
                               _fact(fmt_min(k["mean_delay"]), "Verspätung im Mittel"),
                               _fact(fmt_pct(k["share_canceled"]), "ausgefallen"), class_="kpis"),
                        ui.div(f"{period}, Halte ab {DELAY_THRESHOLD} min gelten als verspätet", class_="period"),
                    )

            with ui.div(id="map-time", class_="map-panel"):
                with ui.div(class_="time"):
                    ui.tags.button("▶", type="button", class_="play", title="Tag abspielen", **_ctl("play"))
                    ui.tags.input(type="range", min="0", max="23", value="17", disabled="",
                                  **{"aria-label": "Stunde", **_ctl("hour")})
                    ui.div("Ganzer Tag", class_="clock num", **_ctl("clock"))
                    ui.tags.button("Nach Stunde", type="button", class_="all", **_ctl("allday"))
                ui.div("Stundenwerte: ganzes Jahr (der Monatsfilter gilt hier nicht)", class_="note",
                       hidden="", **_ctl("hour-note"))

            with ui.div(id="station-card", class_="map-panel card"):
                ui.input_action_button("close_card", "×", class_="card-x", title="Schließen")

                @render.ui
                def station_card_body():
                    sid = selected_station()
                    if sid is None:
                        return ui.div("Klicke auf einen Bahnhof, um sein Profil zu sehen.", class_="card-empty")
                    c = card_data(sid, map_points(), map_hours())
                    if c is None:
                        return ui.div("Für diese Auswahl gibt es keine Daten zu diesem Bahnhof.", class_="card-empty")
                    n = f"{c['n_stops']:,}".replace(",", ".")
                    meta = f"{n} Halte" + (" in den gewählten Monaten" if months_filtered() else " im Jahr")
                    if c["is_major"]:
                        meta += ", großer Bahnhof (DB-Kategorie 1–2)"
                    top = max([0.3] + [v for v in c["bars"] if v is not None])
                    bars = [ui.tags.i(title=f"{h} Uhr: {fmt_pct(v)}", **{"data-h": str(h)},
                                      style=f"height:{1 if v is None else max(2, v / top * 100):.0f}%;"
                                            f"background:{share_color(v) or RULE}")
                            for h, v in enumerate(c["bars"])]
                    return ui.TagList(
                        ui.p(c["name"], class_="name"),
                        ui.div(meta, class_="meta"),
                        ui.div(_fact(fmt_pct(c["share"]), "verspätet"), _fact(fmt_min(c["mean"]), "im Mittel"),
                               _fact(fmt_pct(c["canc"]), "ausgefallen"), class_="facts"),
                        ui.h3("Anteil verspätet nach Uhrzeit"),
                        ui.div(*bars, class_="bars"),
                        ui.div(*[ui.span(t) for t in ["0 Uhr", "6", "12", "18", "23"]], class_="axis"),
                        ui.div("Stundenwerte: ganzes Jahr", class_="note") if months_filtered() else None,
                    )

                ui.input_action_button("open_profile", "Ganzes Profil öffnen", class_="card-open")
    ui.include_js(HERE / "www" / "map.js", method="inline")

# ---------- Zeitmuster ----------
@reactive.calc
def sample_delays() -> pd.DataFrame:
    """Sampled stops with a reported delay for the current filters (kept apart from the chart switches)."""
    s = filter_frame(tables()["stops_sample"], months_selected(), categories_selected())
    return s.loc[s["arr_delay"].notna(), ["train_category", "arr_delay"]]


def filtered(table: str) -> pd.DataFrame:
    return filter_frame(tables()[table], months_selected(), categories_selected())


@reactive.calc
def filtered_daily() -> pd.DataFrame:
    return ratios(filtered("agg_daily_type"), ["date", "is_holiday_national", "train_category"])


with ui.nav_panel("Zeitmuster"):
    with ui.div(class_="tab-scroll"):
        ui.p("Wann Züge verspätet sind: nach Stunde und Wochentag, über die Monate, an einzelnen Tagen und "
             "wie sich die Minuten verteilen.", class_="tab-intro")
        ui.input_radio_buttons("time_value", "Kennzahl", VALUE_LABELS, inline=True)
        with ui.layout_columns(col_widths={"sm": 12, "xl": [7, 5]}, fill=False):
            with ui.card(full_screen=True, height="400px"):
                ui.card_header("Wann im Tag und in der Woche?")

                @render_widget
                def time_heatmap():
                    return figure_or_placeholder(
                        ratios(filtered("agg_hour_weekday_type"), ["hour", "weekday"]),
                        lambda d: heatmap_hour_weekday(d, input.time_value()))

            with ui.card(full_screen=True, height="400px"):
                ui.card_header("Verlauf über die Monate")

                @render_widget
                def time_months():
                    return figure_or_placeholder(
                        ratios(month_type(), ["month", "train_category"]),
                        lambda d: line_by_month(d, input.time_value()))

        with ui.layout_columns(col_widths={"sm": 12, "xl": [7, 5]}, fill=False):
            with ui.card(full_screen=True, height="420px"):
                with ui.card_header(class_="card-head"):
                    ui.span("Wie verteilen sich die Verspätungen?")
                    ui.input_switch("hist_log", "Logarithmische y-Achse", True)

                @render_widget
                def time_hist():
                    log_y = input.hist_log()
                    return figure_or_placeholder(sample_delays(), lambda d: delay_histogram(d["arr_delay"], log_y))

                with ui.card_footer():

                    @render.text
                    def sample_note():
                        n = f"{len(sample_delays()):,}".replace(",", ".")
                        return f"Stichprobe: {n} Halte mit gemeldeter Ankunft (je Monat gleich viele Halte gezogen)"

            with ui.card(full_screen=True, height="420px"):
                ui.card_header("Verspätung je Zugkategorie")

                @render_widget
                def time_box():
                    return figure_or_placeholder(sample_delays(), boxplot_by_category)

                ui.card_footer("Gleiche Stichprobe wie links")

        with ui.card(full_screen=True, height="400px"):
            ui.card_header("Tag für Tag")

            @render_widget
            def time_daily():
                return figure_or_placeholder(filtered_daily(), lambda d: daily_line(d, input.time_value()))

# ---------- Bahnhöfe & Linien ----------
@reactive.calc
def station_info() -> pd.DataFrame:
    return station_names(tables()["stations"]).set_index("station_id")


@reactive.calc
def current_station() -> str:
    """The picked station_id (silent until the picker is bound and filled)."""
    sid = req(_input_or_none(input.station))
    return req(sid if sid in station_info().index else None)


@reactive.calc
def line_kpi() -> pd.DataFrame:
    return filter_frame(tables()["agg_line_kpi"], None, categories_selected())


@reactive.effect
def _line_choices():
    """Lines of the selected categories; the current line stays picked while it is still offered."""
    choices = line_choices(line_kpi())
    with reactive.isolate():
        current = _input_or_none(input.line)
    # An empty dict leaves the old options in the browser, so "no lines" is sent as one empty option.
    ui.update_selectize("line", choices=choices or {"": ""},
                        selected=current if current in choices else next(iter(choices), ""))


@reactive.calc
def parcoords_lines() -> tuple[pd.DataFrame, int]:
    return line_table(line_kpi(), input.parcoords_top())


def _min_stops() -> int:
    """The ranking threshold; an emptied or negative field counts as 0 (all stations)."""
    v = _input_or_none(input.min_stops)
    return max(int(v), 0) if isinstance(v, (int, float)) else 0


with ui.nav_panel(PROFILE_TAB):
    with ui.div(class_="tab-scroll"):
        ui.p("Welche Bahnhöfe und Zuglinien besonders unpünktlich sind und wo entlang einer Linie die "
             "Verspätung wächst.", class_="tab-intro")

        @render.ui
        def profile_month_note():
            if not months_filtered():
                return None
            return ui.p("Der Monatsfilter gilt hier nur für die Rangliste und den Zugmix; Stundenprofil, "
                        "Wochenraster und Linien zeigen das ganze Jahr.", class_="note tab-note")

        with ui.layout_columns(col_widths={"sm": 12, "xl": [7, 5]}, fill=False):
            with ui.card(full_screen=True):
                with ui.card_header(class_="card-head"):
                    ui.span("Bahnhöfe im Vergleich")
                    ui.input_numeric("min_stops", "Mindestanzahl Halte", 5000, min=0, step=1000)

                @render.data_frame
                def station_table():
                    df = station_ranking(tables()["stations"], month_type(), _min_stops())
                    return render.DataGrid(df, filters=True, height="560px", summary="Zeilen {start} bis {end} von {total}")

                ui.card_footer(f"Verhältnisse aus weniger als 20 Halten bleiben leer. Halte ab {DELAY_THRESHOLD} min "
                               "gelten als verspätet.")

            with ui.div():
                with ui.card(full_screen=True, height="360px"):
                    with ui.card_header(class_="card-head"):
                        ui.span("Bahnhofsprofil")
                        ui.input_selectize("station", "Bahnhof", choices=[],
                                           options={"placeholder": "Bahnhof suchen …", "onInitialize": TYPE_TO_SEARCH})

                    @render_widget
                    def station_hours_chart():
                        hours = filter_frame(tables()["agg_station_hour_type"], None, categories_selected())
                        return figure_or_placeholder(
                            station_hour_profile(tables()["stations"], hours, current_station()), station_profile)

                    ui.card_footer("Anteil verspätet nach Stunde (ganzes Jahr), darunter die Halte je Stunde")

                with ui.card(full_screen=True, height="230px"):
                    ui.card_header("Welche Züge halten hier?")

                    @render_widget
                    def station_mix_chart():
                        rows = station_rows(tables()["stations"], month_type(), current_station(), ["train_category"])
                        return figure_or_placeholder(rows, station_mix)

        with ui.card(full_screen=True, height="400px"):
            ui.card_header("Wann im Tag und in der Woche?")

            @render_widget
            def station_week_chart():
                sid = current_station()
                if not station_info().loc[sid, "is_major"]:
                    return empty_figure("Wochenraster nur für große Bahnhöfe (DB-Kategorie 1–2).<br>"
                                        "Das Stundenprofil oben gilt für alle Wochentage.")
                week = filter_frame(tables()["agg_major_hour_weekday_type"], None, categories_selected())
                return figure_or_placeholder(station_rows(tables()["stations"], week, sid, ["hour", "weekday"]),
                                             station_heatmap)

        with ui.card(full_screen=True, height="440px"):
            with ui.card_header(class_="card-head"):
                ui.span("Wie wächst die Verspätung entlang einer Linie?")
                ui.input_selectize("line", "Linie", choices=[], options={"placeholder": "Linie suchen …", "onInitialize": TYPE_TO_SEARCH})

            @render_widget
            def route_chart():
                key = _input_or_none(input.line)
                if not key or key not in set(line_kpi()["line_key"]):
                    return empty_figure()
                return figure_or_placeholder(line_route(tables()["agg_line_route"], key), route_profile)

            ui.card_footer("Eine Linie ist Zugart, Nummer und Ziel. Die Position zählt die Halte ab dem Start; "
                           "fährt ein Zug an manchen Tagen anders, mischen sich an einer Position mehrere Bahnhöfe "
                           "(siehe Tooltip). Positionen mit weniger als 20 Halten bleiben leer.")

        with ui.card(full_screen=True, height="480px"):
            with ui.card_header(class_="card-head"):
                ui.span("Linien im Vergleich")
                ui.input_slider("parcoords_top", "Linien (nach Halten)", 20, 300, 100, step=10)

            @render_widget
            def parcoords_chart():
                lines, _ = parcoords_lines()
                return figure_or_placeholder(lines, parcoords)

            with ui.card_footer():

                @render.text
                def parcoords_note():
                    _, dropped = parcoords_lines()
                    note = "Jede Linie im Bild ist eine Zuglinie; Ziehen auf einer Achse filtert."
                    if dropped:
                        note += f" {dropped} Linien ohne vollständige Werte ausgelassen."
                    return note

# ---------- Zusammenhänge ----------
ASSOC_TEXT = f"""
- **Cramér's V** misst, wie eng ein Faktor mit „verspätet ja/nein“ (ab {DELAY_THRESHOLD} min) zusammenhängt,
von 0 (unabhängig) bis 1 (vollständig bestimmt); es beruht auf dem χ² der Kreuztabelle.
- **η² (Korrelationsverhältnis)** ist der Anteil der Streuung der Ankunftsverspätung in Minuten, den die Gruppen
des Faktors erklären, von 0 bis 1.
- **Information Value** summiert die Weight-of-Evidence-Werte eines Faktors; als Faustregel gilt unter 0,02 kein,
bis 0,1 ein schwacher, bis 0,3 ein mittlerer und darüber ein starker Zusammenhang.
- **Weight of Evidence** einer Ausprägung ist der Logarithmus aus ihrem Anteil an allen verspäteten Halten geteilt
durch ihren Anteil an allen nicht verspäteten; über 0 heißt öfter verspätet als in der ganzen Auswahl.

**Vorheriger Halt verspätet** ist keine eigene Ursache: Wer verspätet abfährt, kommt meist verspätet an.
Der Faktor zeigt, wie stark sich Verspätung entlang der Fahrt fortsetzt. Alle Maße beschreiben Zusammenhänge
in der Stichprobe, keine Ursachen, und die Faktoren hängen auch untereinander zusammen
(etwa Fernverkehr und große Bahnhöfe).
"""


@reactive.calc
def factor_sample() -> pd.DataFrame:
    """The whole stop sample with readable, ordered factor levels; prepared once per bundle, same index."""
    return prepare_factors(tables()["stops_sample"])


@reactive.calc
def assoc_rows() -> pd.DataFrame:
    """Sampled stops with a reported arrival for the current filters, with factor levels."""
    s = filter_frame(tables()["stops_sample"], months_selected(), categories_selected())
    return factor_sample().loc[s.index[s["delayed"].notna()]]


@reactive.calc
def assoc_table() -> pd.DataFrame:
    return association_table(assoc_rows())


def _factor() -> str:
    f = _input_or_none(input.factor)
    return f if f in FACTORS else next(iter(FACTORS))


with ui.nav_panel("Zusammenhänge"):
    with ui.div(class_="tab-scroll"):
        ui.p("Welche Merkmale eines Halts, etwa Zugkategorie, Tageszeit oder ein verspäteter Halt davor, "
             "mit Verspätung zusammenhängen und wie stark.", class_="tab-intro")
        with ui.layout_columns(col_widths={"sm": 12, "xl": [5, 7]}, fill=False):
            with ui.card(full_screen=True, height="420px"):
                with ui.card_header(class_="card-head"):
                    ui.span("Was hängt mit Verspätung zusammen?")
                    ui.input_radio_buttons("assoc_metric", "Maß", ASSOC_METRICS, inline=True)

                @render_widget
                def assoc_chart():
                    if assoc_rows().empty:
                        return empty_figure()
                    return association_bars(assoc_table(), input.assoc_metric(), highlight=_factor())

                with ui.card_footer():

                    @render.text
                    def assoc_note():
                        n = f"{len(assoc_rows()):,}".replace(",", ".")
                        return f"Stichprobe: {n} Halte mit gemeldeter Ankunft. Dunkel: der gewählte Faktor."

            with ui.card(full_screen=True, height="420px"):
                with ui.card_header(class_="card-head"):
                    ui.span("Welche Ausprägung fällt auf?")
                    ui.input_select("factor", "Faktor", FACTORS)

                @render_widget
                def woe_chart():
                    rows = assoc_rows()
                    if rows.empty:
                        return empty_figure()
                    table, _ = woe_iv(rows[_factor()], rows["delayed"])
                    if len(table) < 2:  # WoE compares levels; one level is always 0
                        return empty_figure(f"Nur eine Ausprägung in der Auswahl: {table['level'].iloc[0]}")
                    return woe_bars(table)

                ui.card_footer("Über 0 (rot): öfter verspätet als in der ganzen Auswahl, unter 0 (blau): seltener. "
                               "Grau: weniger als 20 Halte.")

        with ui.layout_columns(col_widths={"sm": 12, "xl": [6, 6]}, fill=False):
            with ui.card(full_screen=True, height="420px"):
                ui.card_header("Wie groß ist jede Gruppe, und wie oft ist sie verspätet?")

                @render_widget
                def mosaic_chart():
                    rows = assoc_rows()
                    if rows.empty:
                        return empty_figure()
                    return mosaic(contingency(rows, _factor()), FACTORS[_factor()])

                ui.card_footer("Faktor wie oben. Die Stichprobe zieht je Monat gleich viele Halte, "
                               "deshalb sind die Monate gleich breit.")

            with ui.card(full_screen=True, height="420px"):
                ui.card_header("Wird Verspätung mitgenommen?")

                @render_widget
                def prev_scatter():
                    rows = assoc_rows()
                    if rows["prev_dep_delay"].notna().sum() == 0:
                        return empty_figure()
                    return scatter_prev_delay(rows)

                ui.card_footer(f"Punkte: höchstens {SCATTER_POINTS:,} Halte der Stichprobe, ".replace(",", ".")
                               + f"gezeigt bis {SCATTER_X[1]} min vorher und {SCATTER_Y[1]} min hier. "
                               "Linie: Mittelwert aller Halte je Minute (ab 20 Halten).")

        with ui.card(fill=False):
            ui.card_header("Was die Maße bedeuten")
            ui.markdown(ASSOC_TEXT)

# ---------- Cluster ----------
CLUSTER_TAB = "Cluster"
MODEL_TAB = "Vorhersage"
sklearn_state = reactive.value(None)  # None: not loaded yet, True: ready, str: message for the tab


@reactive.effect
async def _load_sklearn():
    """Import scikit-learn only when a tab that needs it is opened (it costs seconds in the browser)."""
    if _input_or_none(input.tabs) not in (CLUSTER_TAB, MODEL_TAB):
        return
    with reactive.isolate():
        if sklearn_state() is True:
            return
    sklearn_state.set(await ensure_sklearn())


def _cluster_min_stops() -> int:
    v = _input_or_none(input.cluster_min_stops)
    return max(int(v), 0) if isinstance(v, (int, float)) else 0


@reactive.calc
def cluster_hours() -> pd.DataFrame:
    """Hourly measures per EVA for the chosen categories (whole year), with the physical station_id."""
    h = filter_frame(tables()["agg_station_hour_type"], None, categories_selected())
    return h.merge(tables()["stations"][["eva", "station_id"]], on="eva", how="inner")


@reactive.calc
def cluster_info() -> pd.DataFrame:
    """Per station_id: stops, valid and delayed stops for the chosen categories, and the name."""
    counts = cluster_hours().groupby("station_id")[["n_stops", "n_valid", "n_delayed"]].sum()
    return counts.join(station_info()[["name"]])


@reactive.calc
def cluster_input() -> pd.DataFrame | str:
    """Profiles and their PCA (independent of k and method, so changing those only re-clusters), or a message."""
    state = sklearn_state()
    if state is None:
        return "Lade scikit-learn …"
    if state is not True:
        return state
    profiles = profile_matrix(cluster_hours(), _cluster_min_stops(), input.profile_mode(), key="station_id")
    if len(profiles) < 5:
        return "Zu wenige Bahnhöfe für diese Auswahl"
    coords, ratios = pca_2d(profiles)
    return {"profiles": profiles, "coords": coords, "ratios": ratios}


@reactive.calc
def cluster_result() -> dict | str:
    """One clustering for all outputs, or the message to show instead."""
    base = cluster_input()
    if isinstance(base, str):
        return base
    labels = order_by_share(cluster_stations(base["profiles"], input.k(), input.method()), cluster_info())
    return {**base, "labels": labels, "info": cluster_info()}


def _cluster_or_message(build: Callable[[dict], go.Figure]) -> go.Figure:
    r = cluster_result()
    return empty_figure(r) if isinstance(r, str) else build(r)


with ui.nav_panel(CLUSTER_TAB):
    with ui.div(class_="tab-scroll"):
        ui.p("Welche Bahnhöfe sich im Tagesverlauf ihrer Verspätung ähneln, in Gruppen eingeteilt.",
             class_="tab-intro")
        with ui.layout_columns(col_widths={"sm": 12, "lg": [4, 8], "xxl": [3, 5, 4]}, fill=False):
            with ui.card():
                ui.card_header("Bahnhöfe nach Tagesprofil gruppieren")
                ui.input_slider("k", "Anzahl Cluster", 2, 5, 4, step=1)
                ui.input_radio_buttons("method", "Verfahren", {"kmeans": "k-Means", "ward": "Hierarchisch (Ward)"})
                ui.input_radio_buttons("profile_mode", "Profil",
                                       {"absolut": "absolut", "relativ": "relativ zum Bahnhofsmittel"})
                ui.input_numeric("cluster_min_stops", "Mindestanzahl gültiger Halte", 5000, min=0, step=1000)
                ui.card_footer("Profil: Anteil verspäteter Halte je Stunde, ganzes Jahr (der Monatsfilter gilt "
                               "hier nicht). Stunden mit weniger als 20 Halten zählen mit dem Bahnhofsmittel.")

            with ui.card(full_screen=True, height="440px"):
                with ui.card_header():

                    @render.text
                    def pca_title():
                        r = cluster_result()
                        if isinstance(r, str):
                            return "Hauptkomponenten"
                        p1, p2 = (f"{x:.0%}".replace(".", ",") for x in r["ratios"])
                        return f"Hauptkomponenten (erklären {p1} und {p2} der Streuung)"

                @render_widget
                def pca_chart():
                    def build(r):
                        pts = r["coords"].assign(cluster=r["labels"], name=r["info"]["name"].reindex(r["coords"].index))
                        return pca_scatter(pts)
                    return _cluster_or_message(build)

            with ui.card(full_screen=True, height="440px"):
                ui.card_header("Mittleres Tagesprofil je Cluster")

                @render_widget
                def cluster_profile_chart():
                    return _cluster_or_message(
                        lambda r: cluster_profiles(r["profiles"], r["labels"], input.profile_mode()))

        with ui.layout_columns(col_widths={"sm": 12, "xl": [7, 5]}, fill=False):
            with ui.card(full_screen=True, height="520px"):
                ui.card_header("Wo liegen die Cluster?")

                @render_widget
                def cluster_map_chart():
                    def build(r):
                        geo = physical_stations(tables()["stations"]).set_index("station_id")[["lat", "lon"]]
                        d = geo.join(r["info"][["name", "n_stops"]], how="inner").join(r["labels"], how="inner")
                        return cluster_map(d.reset_index())
                    return _cluster_or_message(build)

                ui.card_footer("Kreisgröße: Halte im Jahr. Der Tooltip nennt den Cluster. Bahnhöfe ohne Koordinaten "
                               "fehlen auf der Karte.")

            with ui.card(full_screen=True):
                ui.card_header("Die Cluster im Überblick")

                @render.data_frame
                def cluster_table():
                    r = cluster_result()
                    req(not isinstance(r, str))
                    s = cluster_summary(r["profiles"], r["labels"], r["info"])
                    s = s.assign(cluster=s["cluster"].map(cluster_name), share_delayed=(s["share_delayed"] * 100).round(1))
                    s = s.rename(columns={"cluster": "Cluster", "n_stations": "Bahnhöfe",
                                          "share_delayed": "Anteil verspätet (%)", "examples": "Größte Bahnhöfe"})
                    return render.DataGrid(s, summary=False)

                ui.card_footer("Die Nummern folgen dem Anteil verspäteter Halte: Cluster 1 ist der pünktlichste, "
                               "auch nach einem Wechsel von Anzahl, Verfahren oder Profil.")

# ---------- Vorhersage ----------
WHATIF = {"train_category": "whatif_category", "hour_band": "whatif_hour", "weekday": "whatif_weekday",
          "is_holiday": "whatif_holiday", "station_category": "whatif_station_cat"}
WHATIF_RADIOS = {"is_holiday"}
whatif_applied: dict = {}  # the fit the form was last set up for; first fit: reference levels, later: the user's picks
model_cache: dict = {}  # selection -> (pipeline, metrics) or message; this session only (Express runs per session)

MODEL_TEXT = f"""\
Das Modell ist eine **logistische Regression** auf der Stichprobe der Halte mit gemeldeter Ankunft. Es ist ein \
beschreibendes, erklärbares Modell und kein Prognosewerkzeug: Es fasst zusammen, wie die Merkmale gemeinsam mit \
Verspätung auftreten. Ursachen kennt es nicht, und die Verspätung am vorherigen Halt steht erst fest, wenn der Zug \
dort abgefahren ist.

- **AUC** (Fläche unter der ROC-Kurve): die Wahrscheinlichkeit, dass das Modell einem zufällig gezogenen \
verspäteten Halt einen höheren Wert gibt als einem pünktlichen. 0,5 ist Raten, 1 ist fehlerfrei. Gemessen auf 20 % \
der Halte, die das Modell beim Anpassen nicht gesehen hat.
- **Mitgebrachte Verspätung:** Mit der Abfahrtsverspätung am vorherigen Halt liegt die AUC nahe 1, nur mit den \
übrigen Merkmalen deutlich darunter (beide Werte über dem Diagramm). Ob ein Zug verspätet ankommt, entscheidet sich \
also vor allem davor. Sie geht in Minuten von 0 bis {PREV_CAP} ein; frühere Abfahrten zählen als 0.
- **Koeffizienten:** Jede Ausprägung wird mit der häufigsten Ausprägung ihres Merkmals verglichen (der Referenz, \
im Tooltip), bei sonst gleichen Merkmalen und gleicher mitgebrachter Verspätung. +0,7 heißt: Die Chance (Odds), \
verspätet anzukommen, ist etwa doppelt so hoch (e^0,7 ≈ 2).
- **Großer Bahnhof** fehlt als eigenes Merkmal: Große Bahnhöfe sind genau die Kategorien 1 und 2, das Modell sieht \
sie also über die Bahnhofskategorie.
- **Gewichtung:** Verspätete Halte sind seltener, beim Anpassen zählen beide Gruppen gleich viel. Die \
Wahrscheinlichkeit im Kasten ist auf den Anteil verspäteter Halte in der Auswahl zurückgerechnet.
- **Stichprobe:** höchstens {MAX_ROWS:,} Halte der Auswahl (fester Zufallsstart), davon 80 % zum Anpassen.
""".replace("100,000", "100.000")


def _comma(x: float, digits: int = 2) -> str:
    return "–" if pd.isna(x) else f"{x:.{digits}f}".replace(".", ",")


@reactive.calc
def model_fit() -> tuple | str:
    """(pipeline, metrics) for the filtered sample, or the message to show instead."""
    state = sklearn_state()
    if state is None:
        return "Lade scikit-learn …"
    if state is not True:
        return state
    key = (tuple(months_selected()), tuple(categories_selected()), id(tables()))
    if key not in model_cache:  # the filter inputs bind after the first run and repeat the same selection
        model_cache.clear()
        try:
            model_cache[key] = fit_model(assoc_rows())
        except ValueError:
            model_cache[key] = "Zu wenige Halte für ein Modell in dieser Auswahl"
    return model_cache[key]


@reactive.effect
def _whatif_choices():
    """Offer only levels the model has seen, in their natural order; keep the user's pick where it still exists.

    Only while the tab is shown: an effect runs on every tab, and model_fit would refit on each filter change."""
    if _input_or_none(input.tabs) != MODEL_TAB:
        return
    fit = model_fit()
    if isinstance(fit, str):
        return
    if whatif_applied.get("fit") is fit:  # same fit again: the inputs may not have reported the last update yet
        return
    started = "fit" in whatif_applied
    whatif_applied["fit"] = fit
    levels = fit[0].levels_
    with reactive.isolate():
        for f, name in WHATIF.items():
            choices = [lv for lv in factor_sample()[f].cat.categories if lv in levels[f]]
            current = _input_or_none(getattr(input, name))
            pick = current if started and current in choices else levels[f][0]
            update = ui.update_radio_buttons if f in WHATIF_RADIOS else ui.update_select
            update(name, choices=choices, selected=pick)


@reactive.calc
def whatif_probability() -> float:
    fit = model_fit()
    req(not isinstance(fit, str))
    features = {f: _input_or_none(getattr(input, name)) for f, name in WHATIF.items()}
    try:
        return predict_one(fit[0], **features, prev_dep_delay=input.whatif_prev())
    except ValueError:  # a choice from before the last refit; the form is updated next
        raise SilentException()


with ui.nav_panel(MODEL_TAB):
    with ui.div(class_="tab-scroll"):
        ui.p("Wie gut sich aus den Merkmalen eines Halts erklären lässt, ob er verspätet ist, und welche Merkmale "
             "dabei zählen.", class_="tab-intro")
        with ui.layout_columns(col_widths={"sm": 12, "lg": [4, 8]}, fill=False):
            with ui.card():
                ui.card_header("Was wäre, wenn?")
                ui.input_select("whatif_category", FACTORS["train_category"], [c for c in CATEGORIES if c != "Bus/SEV"])
                ui.input_select("whatif_hour", FACTORS["hour_band"], HOUR_BANDS)
                ui.input_select("whatif_weekday", FACTORS["weekday"], WEEKDAY_LABELS)
                ui.input_select("whatif_station_cat", FACTORS["station_category"], [str(c) for c in range(1, 8)])
                ui.input_radio_buttons("whatif_holiday", FACTORS["is_holiday"], ["nein", "ja"], inline=True)
                ui.input_slider("whatif_prev", "Abfahrtsverspätung am vorherigen Halt (min)", 0, PREV_CAP, 0, step=1)

                with ui.value_box():
                    "Wahrscheinlichkeit, verspätet anzukommen"

                    @render.text
                    def whatif_value():
                        p = whatif_probability()
                        return "unter 1 %" if p < 0.005 else "über 99 %" if p > 0.995 else _pct(p, 0)

                    @render.text
                    def whatif_base():
                        fit = model_fit()
                        req(not isinstance(fit, str))
                        return f"Anteil in der Auswahl: {_pct(fit[1]['share_delayed'])}"

                ui.card_footer("Vorbelegt ist je Merkmal der häufigste Wert in der Auswahl; er ist auch die Referenz der "
                               "Gewichte. Große Bahnhöfe sind Kategorie 1 und 2. "
                               "Die übrigen Merkmale machen vor allem dann einen Unterschied, wenn der Zug am vorherigen "
                               f"Halt knapp unter {DELAY_THRESHOLD} Minuten verspätet abgefahren ist (etwa 3 bis 6). "
                               f"Verspätet heißt: Ankunft mindestens {DELAY_THRESHOLD} Minuten nach Plan.")

            with ui.card(full_screen=True, height="600px"):
                with ui.card_header():

                    @render.text
                    def model_title():
                        fit = model_fit()
                        if isinstance(fit, str):
                            return "Was das Modell gewichtet"
                        m = fit[1]
                        return (f"Was das Modell gewichtet · AUC {_comma(m['auc'])} "
                                f"(ohne vorherigen Halt: {_comma(m['auc_factors_only'])})")

                @render_widget
                def coef_chart():
                    fit = model_fit()
                    if isinstance(fit, str):
                        return empty_figure(fit)
                    co = coefficients(fit[0])
                    return coef_bars(co[co["factor"] != PREV])

                with ui.card_footer():

                    @render.text
                    def coef_note():
                        fit = model_fit()
                        req(not isinstance(fit, str))
                        co = coefficients(fit[0]).set_index("feature")["coef"]
                        prev = f"{co[PREV_LABEL]:+.1f}".replace(".", ",")
                        return (f"Rot: öfter verspätet als die Referenz, blau: seltener. Nicht im Diagramm, weil sie "
                                f"alles andere überragt: die Abfahrtsverspätung am vorherigen Halt, {prev} je "
                                f"{PREV_STEP} Minuten.")

        with ui.card(fill=False):
            ui.card_header("Wie das Modell zu lesen ist")
            ui.markdown(MODEL_TEXT)

LIMITS_TEXT = """\
- **Nur gemeldete Ankunftszeiten zählen.** Plankopien und veraltete Prognosen fehlen in allen Verspätungswerten; \
sie ließen Tage mit Lücken im Sammler zu pünktlich aussehen.
- **Ankunft, nicht Abfahrt.** Verspätet heißt: Ankunft mindestens {threshold} Minuten nach Plan. Startbahnhöfe haben \
keine Ankunft und damit keine Verspätung. Die Abfahrtsverspätung dient nur als „Vorheriger Halt verspätet“.
- **Ausfälle** haben keine Verspätung; sie zählen nur in der Ausfallquote.
- **Bus/SEV** hat keine verlässlichen Echtzeitdaten; gezählt werden nur Halte und Ausfälle.
- **Halte ohne Zugart** ({untyped}) sind entfernt.
- **Fehlende Stunden** wie in der Datensatz-Beschreibung. Erwartet werden Tage × 24 Stunden in Ortszeit: Im März \
fehlt deshalb rechnerisch eine Stunde (Umstellung auf Sommerzeit), die doppelte Stunde im Oktober zählt einmal.
- **Keine Ursachen:** Der Datensatz sagt nicht, warum ein Zug verspätet war.
- **Feiertage** gelten nach dem Bundesland des Bahnhofs; für Bahnhöfe ohne Koordinaten nur die bundesweiten.
- **Stichprobe:** Die Seiten Zusammenhänge und Vorhersage sowie Histogramm und Boxplot im Zeitmuster rechnen auf \
einer Stichprobe von 50.000 Halten je Monat, alles andere auf allen Halten.
- **Dünne Werte:** Werte aus weniger als {min_valid} gültigen Halten werden grau oder gar nicht gezeigt.
- **Stundenwerte** (Karte, Stundenprofil, Cluster) gelten für das ganze Jahr; der Monatsfilter ändert sie nicht.
- **Zeitraum** ab 03.11.2025: Vorher sammelte der Datensatz nur rund 130 große Bahnhöfe.
"""

ABOUT_TEXT = """\
### Worum es geht

Diese App erkundet ein Jahr Zugverspätungen in Deutschland, {first} bis {last}: {stops} Halte an {stations} \
Bahnhöfen. Sie zeigt, wo und wann Verspätung entsteht, welche Merkmale mit ihr zusammenhängen, welche Bahnhöfe \
sich ähneln und wie verlässlich die Daten dafür sind.

### Begriffe

- **Verspätet:** Ankunft mindestens {threshold} Minuten nach Plan.
- **Ankunftsverspätung:** Minuten von der geplanten bis zur gemeldeten Ankunftszeit.
- **Ausfall:** Ankunft oder Abfahrt des Halts wurde als ausgefallen gemeldet.
- **Gültiger Halt:** ein Halt mit gemeldeter Ankunftsverspätung. Anteile und Mittelwerte stützen sich nur auf \
gültige Halte und werden erst ab {min_valid} davon gezeigt.
- **Strecke (Karte):** zwei aufeinanderfolgende Halte einer Fahrt. Was ein Zug dort an Verspätung aufbaut oder \
aufholt, ist seine Ankunftsverspätung am zweiten minus seine Abfahrtsverspätung am ersten Halt.

### Methoden

- **Cramér's V:** Stärke des Zusammenhangs zweier kategorialer Merkmale aus dem χ²-Wert ihrer Kreuztabelle, von 0 \
(keiner) bis 1 (vollständig).
- **η² (Korrelationsverhältnis):** Anteil der Streuung der Verspätung in Minuten, den die Gruppen eines Merkmals \
erklären.
- **Weight of Evidence und Information Value:** WoE vergleicht je Ausprägung den Anteil verspäteter mit dem Anteil \
pünktlicher Halte (logarithmiertes Verhältnis); der IV fasst diese Unterschiede zu einer Zahl je Merkmal zusammen.
- **Mosaikplot:** Kreuztabelle als Flächen; die Breite zeigt den Anteil einer Ausprägung, die Höhe den Anteil \
verspäteter Halte darin.
- **Parallelkoordinaten:** Jede Zuglinie ist ein Linienzug über mehrere Kennzahl-Achsen; markierte Bereiche heben \
die passenden Linien hervor.
- **k-Means:** teilt die Bahnhöfe in k Gruppen, sodass jeder Bahnhof zu dem Gruppenmittel gehört, dessen \
Tagesprofil seinem am nächsten liegt.
- **Ward:** hierarchisches Verfahren, das schrittweise die beiden Gruppen vereinigt, deren Vereinigung die Streuung \
innerhalb der Gruppen am wenigsten erhöht.
- **Hauptkomponentenanalyse (PCA):** fasst die 24 Stundenwerte eines Profils in wenigen Achsen zusammen, die \
möglichst viel Streuung erklären; die ersten beiden dienen als Landkarte der Profile.
- **Logistische Regression:** erklärt die Chance (Odds), dass ein Halt verspätet ist, als Summe von Gewichten der \
Merkmale; jedes Gewicht vergleicht eine Ausprägung mit einer Referenz, bei sonst gleichen Merkmalen.
- **AUC:** Fläche unter der ROC-Kurve, die Trennschärfe eines Modells auf Daten, die es nicht gesehen hat, von 0,5 \
(Raten) bis 1 (fehlerfrei).

### Daten und Lizenzen

- Fahrplan- und Echtzeitdaten: Deutsche Bahn, gesammelt von \
[piebro/deutsche-bahn-data](https://github.com/piebro/deutsche-bahn-data), CC BY 4.0.
- Bahnhofskoordinaten: [db-stations](https://github.com/derhuerst/db-stations) 5.0.2 (Daten der DB Station&Service \
AG), CC BY 4.0.
- Hintergrundkarten: [OpenFreeMap](https://openfreemap.org/), © OpenMapTiles, Kartendaten © \
OpenStreetMap-Mitwirkende (ODbL).
- Kartenbibliothek: MapLibre GL JS, BSD-3-Clause.
- Software: Shiny für Python mit Shinylive, plotly, pandas und scikit-learn; Aufbereitung mit DuckDB.

Datenpaket gebaut am {built}.

### Projekt

Quellcode: [github.com/t-groessl/cstat](https://github.com/t-groessl/cstat) · Online-Version: \
[t-groessl.github.io/cstat](https://t-groessl.github.io/cstat/)

Tobias Größl, Master Angewandte Data Science und Künstliche Intelligenz, Hochschule Stralsund. Modul DSKIM1000 \
Computergestützte Statistik, Teilmodul DSKIM1010 Explorative Datenanalyse und Visualisierung \
(Prof. Dr. Gero Szepannek).
"""


# ---------- Datenqualität ----------
def _int(n: float) -> str:
    return f"{int(n):,}".replace(",", ".")


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f} %".replace(".", ",")


@reactive.calc
def dq_month() -> pd.DataFrame:
    dq = tables()["data_quality"]
    return dq.assign(share_canceled=dq["n_canceled"] / dq["n_stops"], share_no_plan=dq["n_no_plan"] / dq["n_stops"])


@reactive.calc
def dq_window() -> tuple:
    """x range shared by the two daily charts, so long gaps line up with bad days."""
    d = pd.to_datetime(tables()["dq_daily"]["date"])
    return d.min() - pd.Timedelta(hours=12), d.max() + pd.Timedelta(hours=12)


@reactive.calc
def dq_facts() -> dict:
    t = tables()
    return label_facts(t["data_quality"], t["dq_daily"], t["collector_runs"])


with ui.nav_panel("Datenqualität"):
    with ui.div(class_="tab-scroll"):
        ui.p("Wie vollständig und verlässlich die Verspätungsangaben sind, und warum die App nur gemeldete "
             "Werte zählt.", class_="tab-intro")
        ui.p("Die Filter gelten hier nicht: Diese Seite zeigt immer das ganze Jahr. Die Ankunftsangaben "
             "betreffen die drei Bahnkategorien, die Monatswerte alle Halte.", class_="note tab-note")

        with ui.layout_columns(col_widths={"sm": 12, "xl": [5, 7]}, fill=False):
            with ui.card():
                ui.card_header("Warum manche Tage zu pünktlich aussehen")

                @render.ui
                def label_story():
                    f = dq_facts()
                    return ui.markdown(
                        "Der Datensatz entsteht aus einem Sammler, der die Echtzeitdaten der DB etwa alle "
                        f"6 Stunden abruft (Median {f['median_gap_h']:.1f} h)".replace(".", ",") + ". Die DB hält "
                        "einen Halt nur etwa 6–7 Stunden nach seiner Ankunft bereit. Verzögert sich ein Lauf oder fällt "
                        "er aus und die Lücke wird länger als 7 Stunden, fehlt für manche Halte die gemeldete Ankunftszeit:\n\n"
                        "- **Plankopie:** Es kam keine Meldung, im Rohdatensatz steht die Planzeit, die Verspätung "
                        "liest sich als 0 Minuten.\n"
                        "- **Veraltete Prognose:** Die letzte Meldung wurde vor der Ankunft abgerufen, die sie "
                        "vorhersagt.\n\n"
                        "Ungefiltert ließen beide solche Tage pünktlicher aussehen, als sie waren. Die App zählt "
                        "deshalb nur gemeldete Ankunftszeiten als Verspätung. "
                        + (f"Ab {month_label(f['first_below_99'])} lag der gemeldete Anteil unter 99 %, "
                           if f["first_below_99"] else "")
                        + f"im {month_label(f['lowest_month'])} bei nur {_pct(f['lowest_share'])}; "
                        + f"am schlechtesten war der {f['worst_day']} mit {_pct(f['worst_share'], 0)} nicht "
                        "gemeldeten Angaben.")

            with ui.card(full_screen=True, height="400px"):
                ui.card_header("Woher die Ankunftszeiten kommen")

                @render_widget
                def label_chart():
                    return label_source_bars(tables()["data_quality"])

                ui.card_footer("Anteile je Monat an allen Ankunftsangaben der Bahnkategorien. Nur „gemeldet“ "
                               "geht in die Verspätungswerte der App ein.")

        with ui.card(full_screen=True, height="340px"):
            ui.card_header("Abstand zwischen den Läufen des Sammlers")

            @render_widget
            def gaps_chart():
                return collector_gaps(tables()["collector_runs"], dq_window(), GAP_LIMIT_H)

            with ui.card_footer():

                @render.text
                def gaps_note():
                    over = dq_facts()["gaps_over_7h"]
                    months = " · ".join(f"{month_label(m)[:3]} {n}" for m, n in over.items())
                    rise = dq_facts()["gaps_rise"]
                    more = f" Ab {month_label(rise)} werden sie häufiger." if rise else ""
                    return f"Lücken über {GAP_LIMIT_H} h je Monat: {months}.{more}"

        with ui.card(full_screen=True, height="340px"):
            ui.card_header("Nicht gemeldete Ankunftszeiten je Tag")

            @render_widget
            def bad_daily_chart():
                return bad_labels_daily(tables()["dq_daily"], dq_window())

            with ui.card_footer():

                @render.text
                def bad_daily_note():
                    f = dq_facts()
                    return (f"An {f['bad_days']} von {f['n_days']} Tagen waren mehr als 5 % der Ankunftsangaben "
                            "nicht gemeldet. Die Spitzen liegen auf den langen Lücken darüber.")

        with ui.layout_columns(col_widths={"sm": 12, "xl": [7, 5]}, fill=False):
            with ui.card():
                ui.card_header("Die fünf schlechtesten Tage")

                @render.data_frame
                def worst_days_table():
                    return render.DataGrid(worst_days(tables()["dq_daily"], 5), summary=False)

            with ui.card():
                ui.card_header("Bahnhöfe ohne Koordinaten")

                @render.ui
                def unmatched_card():
                    t = tables()
                    u = unmatched_stations(t["stations"], t["manifest"], int(t["data_quality"]["n_stops"].sum()))
                    return ui.markdown(
                        f"**{u['count']} Bahnhofsnummern** mit {_int(u['stops'])} Halten ({_pct(u['share'], 2)} "
                        "aller Halte) fanden keinen Eintrag in db-stations. Sie zählen in allen Kennzahlen, "
                        "fehlen aber auf den Karten; Feiertage gelten für sie nur bundesweit.\n\n"
                        f"Die größten: {', '.join(u['largest'])}.")

        with ui.card(full_screen=True):
            ui.card_header("Monatswerte")

            @render.data_frame
            def dq_table():
                return render.DataGrid(quality_table(tables()["data_quality"]), summary=False)

            ui.card_footer("Fehlende Stunden: Stunden ohne einen einzigen Halt. Stunden ohne Fahrplandaten: mehr "
                           "als die Hälfte der Halte ohne Planeintrag (die „verlorenen Stunden“ der "
                           "Datensatz-Beschreibung). Ohne Ankunftsverspätung: keine gemeldete Ankunftszeit (Startbahnhöfe, Bus/SEV, "
                           "Plankopien, veraltete Prognosen); Ausfälle nicht mitgezählt.")

        with ui.layout_columns(col_widths={"sm": 12, "lg": [4, 4, 4]}, fill=False):
            with ui.card(full_screen=True, height="300px"):
                ui.card_header("Stunden ohne Fahrplandaten")

                @render_widget
                def dq_planless_chart():
                    return dq_bars(dq_month(), "n_planless_hours", "Stunden")

            with ui.card(full_screen=True, height="300px"):
                ui.card_header("Ausfallquote")

                @render_widget
                def dq_canceled_chart():
                    return dq_bars(dq_month(), "share_canceled", "Anteil ausgefallener Halte")

            with ui.card(full_screen=True, height="300px"):
                ui.card_header("Halte ohne Planeintrag")

                @render_widget
                def dq_no_plan_chart():
                    return dq_bars(dq_month(), "share_no_plan", "Anteil der Halte")

        with ui.card(fill=False):
            ui.card_header("Grenzen der Daten")

            @render.ui
            def limits():
                untyped = _int(tables()["data_quality"]["n_untyped"].sum())
                return ui.markdown(LIMITS_TEXT.format(threshold=DELAY_THRESHOLD, min_valid=MIN_VALID, untyped=untyped))


# ---------- Über ----------
with ui.nav_panel("Über"):
    with ui.div(class_="tab-scroll"):
        with ui.div(class_="about"):

            @render.ui
            def about():
                t = tables()
                months = t["manifest"]["months"]
                return ui.markdown(ABOUT_TEXT.format(
                    first=month_label(months[0]), last=month_label(months[-1]),
                    stations=_int(t["stations"]["station_id"].nunique()),
                    stops=_int(t["data_quality"]["n_stops"].sum()),
                    built=pd.Timestamp(t["manifest"]["built_at"]).strftime("%d.%m.%Y"),
                    threshold=DELAY_THRESHOLD, min_valid=MIN_VALID))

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
            return (f"Ausgewählt: {period_label(months_selected(), tables()['manifest']['months'])}. "
                    f"Verspätet heißt: Ankunft mindestens {DELAY_THRESHOLD} Minuten nach Plan.")
