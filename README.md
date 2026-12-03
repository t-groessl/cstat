# Zugverspätungen explorieren – Shiny-App

Projekt für das Modul **DSKIM1000 Computergestützte Statistik**, Teilmodul **DSKIM1010 Explorative Datenanalyse und
Visualisierung** (Prof. Dr. Gero Szepannek),
Master Angewandte Data Science und Künstliche Intelligenz, Hochschule Stralsund.

Datenquelle: [piebro/deutsche-bahn-data](https://github.com/piebro/deutsche-bahn-data)
(Daten: Deutsche Bahn, CC BY 4.0; gespiegelt auf
[Hugging Face](https://huggingface.co/datasets/piebro/deutsche-bahn-data)).
Bahnhofskoordinaten: [db-stations](https://github.com/derhuerst/db-stations) 5.0.2 (Daten der DB Station&Service AG,
CC BY 4.0). Hintergrundkarten: [OpenFreeMap](https://openfreemap.org/), © OpenMapTiles, Kartendaten ©
OpenStreetMap-Mitwirkende (ODbL).

## Was die App zeigt

- **Karte:** Anteil verspäteter Halte je Bahnhof, nach Stunde abspielbar, mit Steckbrief je Bahnhof; Strecken, auf
  denen Züge Verspätung aufbauen oder aufholen.
- **Zeitmuster:** Stunde × Wochentag, Monate, Tage mit Feiertagen, Verteilung der Verspätung.
- **Bahnhöfe & Linien:** Rangliste, Stundenprofil und Zugmix eines Bahnhofs, Verlauf einer Linie,
  Parallelkoordinaten der Linien.
- **Zusammenhänge:** Cramér's V, η² und Information Value je Merkmal, Weight of Evidence, Mosaikplot,
  Streudiagramm zur Verspätung am vorherigen Halt.
- **Cluster:** Bahnhöfe nach ihrem Tagesprofil gruppiert (k-Means oder Ward), Hauptkomponenten, Karte.
- **Vorhersage:** logistische Regression als erklärbares Modell, Gewichte der Merkmale, AUC mit und ohne
  Verspätung am vorherigen Halt, Was-wäre-wenn-Formular.
- **Datenqualität:** woher die Ankunftszeiten kommen, Lücken im Sammler, schlechteste Tage, Monatswerte und
  Grenzen der Daten.
- **Über:** Begriffe, Methoden, Quellen und Lizenzen.

## App starten (Nutzer:innen / Prüfer)

Die App liest nur die kleinen, vorverarbeiteten Dateien in `data/processed/`.
Die Rohdaten werden **nicht** benötigt.

Mit [uv](https://docs.astral.sh/uv/) (empfohlen, installiert Python und Pakete automatisch):

```bash
uv run shiny run app/app.py
```

Ohne uv (Python 3.11 bis 3.13; getestet mit 3.12 und 3.13. Für Windows, macOS ab 12 und Linux gibt es alle
Pakete als fertige Wheels, es wird nichts kompiliert. Für Python 3.14 fehlt duckdb 1.1.2):

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows  |  source .venv/bin/activate (macOS/Linux)
pip install -r requirements.txt
shiny run app/app.py
```

Danach http://127.0.0.1:8000 im Browser öffnen.

## Online-Version

**https://t-groessl.github.io/cstat/** (wird nach jedem Push auf `main` neu gebaut)

Die Online-Version ist derselbe Code wie die lokale App, läuft aber vollständig im Browser
([Shinylive](https://shiny.posit.co/py/docs/shinylive.html): Python über WebAssembly, kein Server).
Der erste Aufruf lädt Python und die Pakete (ca. 100 MB) und dauert je nach Verbindung bis zu einer Minute
(gemessen im Dezember 2026 ohne Cache: 37–57 s); danach kommen die Dateien aus dem Browser-Cache. Vor einer
Vorführung die Seite also einmal vorher öffnen. Hängt der erste Aufruf länger als zwei Minuten, die Seite neu
laden. Die Hintergrundkarte kommt von [OpenFreeMap](https://openfreemap.org/) und braucht eine Internetverbindung.

Die lokale App (oben) bleibt der vorgesehene Weg: Sie startet schneller und rechnet Filterwechsel schneller.

Die Seite lokal bauen und ansehen:

```bash
uv run shinylive export app site
mkdir -p site/data && cp data/processed/*.parquet data/processed/manifest.json site/data/
uv run python -m http.server 8080 -d site
```

## Daten neu aufbereiten (nur Entwicklung)

Die Rohdaten liegen als monatliche Parquet-Dateien `data-YYYY-MM.parquet` vor (2024-07 bis 2025-10: ~100 größte
Bahnhöfe, ca. 60 MB/Monat;
ab 2025-11: alle Bahnhöfe, ca. 350–380 MB/Monat; gesamt ca. 5,3 GB).
Die App nutzt den Zeitraum 2025-11-03 bis 2026-10-31. Dafür werden je Monat zwei Dateien gebraucht:
die Halte (`monthly_processed_data/`) und die Änderungs-Snapshots (`monthly_processed_data_change/`, zusammen ca.
6,6 GB), aus denen die Qualität jeder Verspätungsangabe bestimmt wird. Dazu kommen die Bahnhofskoordinaten aus
[db-stations](https://github.com/derhuerst/db-stations) 5.0.2.

```bash
uv run hf download piebro/deutsche-bahn-data --repo-type dataset --include "monthly_processed_data/data-2025-1[12].parquet" --include "monthly_processed_data/data-2026-*.parquet" --include "monthly_processed_data_change/data-2025-1[12].parquet" --include "monthly_processed_data_change/data-2026-*.parquet" --local-dir data/raw
curl -L -o data/raw/db-stations-full.ndjson https://unpkg.com/db-stations@5.0.2/full.ndjson
```

Spalten und Typen aller 24 Dateien prüfen:

```bash
uv run python -m etl.schema data/raw/monthly_processed_data/data-2025-1[12].parquet data/raw/monthly_processed_data/data-2026-*.parquet
uv run python -m etl.schema --change data/raw/monthly_processed_data_change/data-2025-1[12].parquet data/raw/monthly_processed_data_change/data-2026-*.parquet
```

Anschließend das Datenpaket bauen (ca. 5–10 Minuten, bis zu 20 GB RAM):

```bash
uv run python -m etl.build --raw data/raw/monthly_processed_data --changes data/raw/monthly_processed_data_change --stations data/raw/db-stations-full.ndjson --interim data/interim --out data/processed --months 2025-11 2026-10
```

Der Lauf schreibt je Monat eine Zwischendatei nach `data/interim/` (gitignored; `--skip-interim` verwendet vorhandene
wieder) und danach 14 Tabellen plus `manifest.json` nach `data/processed/`. Jeder Halt bekommt eine Qualitätsklasse
für seine Verspätungsangabe (gemeldet, Plankopie, veraltete Prognose, …); nur gemeldete Werte zählen als Verspätung.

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
