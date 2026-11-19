# Zugverspätungen explorieren – Shiny-App

Projekt für das Modul **DSKIM1000 Computergestützte Statistik**, Teilmodul **DSKIM1010 Explorative Datenanalyse und
Visualisierung** (Prof. Dr. Gero Szepannek),
Master Angewandte Data Science und Künstliche Intelligenz, Hochschule Stralsund.

Datenquelle: [piebro/deutsche-bahn-data](https://github.com/piebro/deutsche-bahn-data)
(Daten: Deutsche Bahn, CC BY 4.0; gespiegelt auf
[Hugging Face](https://huggingface.co/datasets/piebro/deutsche-bahn-data)).

> Status: Projekt aufgesetzt, Konzept in `docs/superpowers/specs/`. Noch keine App.

## App starten (Nutzer:innen / Prüfer)

Die App liest nur die kleinen, vorverarbeiteten Dateien in `data/processed/`.
Die Rohdaten werden **nicht** benötigt.

Mit [uv](https://docs.astral.sh/uv/) (empfohlen, installiert Python und Pakete automatisch):

```bash
uv run shiny run app/app.py
```

Ohne uv (Python ≥ 3.11 vorausgesetzt):

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows  |  source .venv/bin/activate (macOS/Linux)
pip install -r requirements.txt
shiny run app/app.py
```

Danach http://127.0.0.1:8000 im Browser öffnen.

## Daten neu aufbereiten (nur Entwicklung)

Die Rohdaten liegen als monatliche Parquet-Dateien `data-YYYY-MM.parquet` vor (2024-07 bis 2025-10: ~100 größte
Bahnhöfe, ca. 60 MB/Monat;
ab 2025-11: alle Bahnhöfe, ca. 350–380 MB/Monat; gesamt ca. 5,3 GB).

```bash
uv run --with huggingface-hub hf download piebro/deutsche-bahn-data --repo-type dataset --include "monthly_processed_data/data-2025-1[12].parquet" --include "monthly_processed_data/data-2026-*.parquet" --local-dir data/raw
```

Anschließend die Aggregate bauen (Skript folgt):

```bash
uv run python etl/build.py
```

## Struktur

```
app/            Shiny-App (liest data/processed)
app/www/        statische Assets (CSS, Bilder)
etl/            einmalige Datenaufbereitung: Rohdaten -> kleine Aggregate
data/raw/       Rohdaten (gitignored)
data/processed/ aggregierte Parquet-Dateien, die mit der App ausgeliefert werden
docs/           Konzept, Plan, Datensatz-Spickzettel
notebooks/      reproduzierbare Datenanalysen (Abdeckung, Labelqualität)
reports/        Abbildungen aus den Notebooks
```

## Modulfakten

|                            |                                                                                                                                                                                                                                 |
|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Modul                      | DSKIM1000 Computergestützte Statistik, 6 ECTS, 180 h, 9,75 % der Gesamtnote                                                                                                                                                     |
| Teilmodul                  | DSKIM1010 Explorative Datenanalyse und Visualisierung (3 ECTS, 2 SWS), Szepannek                                                                                                                                                |
| Prüfung                    | Experimentelle Arbeit (60 Stunden)                                                                                                                                                                                              |
| Inhalte lt. Studienordnung | multivariate deskriptive Kennzahlen (Korrelation, Cramér's V, Information Value), grafische Datenanalyse (Histogramme, Boxplots, Scatterplots, Barplots, Mosaicplots, Parallel Coordinates), grundlegendes unüberwachtes Lernen |
