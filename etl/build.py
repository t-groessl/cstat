"""Build the app's data bundle: raw + change files -> interim files -> data/processed.

uv run python -m etl.build --raw data/raw/monthly_processed_data \
    --changes data/raw/monthly_processed_data_change --stations data/raw/db-stations-full.ndjson \
    --interim data/interim --out data/processed --months 2025-11 2026-10 [--skip-interim]
"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from etl import aggregate as ag
from etl.labels import collector_runs
from etl.stations import build_stations, load_station_index
from etl.transform import build_interim, connect, holiday_dates, holiday_table


def month_range(first: str, last: str) -> list[str]:
    """Months from first to last inclusive, as YYYY-MM."""
    y, m = map(int, first.split("-"))
    months = []
    while f"{y:04d}-{m:02d}" <= last:
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def assemble_tables(con, stations: pd.DataFrame, months: list[str], change_paths: list[Path],
                    per_month: int = 50_000, min_stops: int = 6000) -> dict[str, pd.DataFrame]:
    """The 14 bundle tables, from a connection prepared with aggregate.register."""
    return {
        "stops_sample": ag.stops_sample(con, months, per_month),
        "agg_station_month_type": ag.agg_station_month_type(con),
        "agg_station_hour_type": ag.agg_station_hour_type(con),
        "agg_major_hour_weekday_type": ag.agg_major_hour_weekday_type(con),
        "agg_hour_weekday_type": ag.agg_hour_weekday_type(con),
        "agg_daily_type": ag.agg_daily_type(con),
        "agg_line_route": ag.agg_line_route(con, min_stops),
        "agg_line_kpi": ag.agg_line_kpi(con, min_stops),
        "agg_station_kpi": ag.agg_station_kpi(con),
        "agg_stretch": ag.agg_stretch(con),
        "stations": stations,
        "data_quality": ag.data_quality(con, months),
        "dq_daily": ag.dq_daily(con),
        "collector_runs": collector_runs(change_paths),
    }


def write_bundle(tables: dict[str, pd.DataFrame], out_dir: Path) -> dict[str, int]:
    """Write each table as <name>.parquet (zstd, pyarrow) and return the bytes per file."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = {}
    for name, df in tables.items():
        path = out_dir / f"{name}.parquet"
        df.to_parquet(path, engine="pyarrow", compression="zstd", index=False)
        sizes[name] = path.stat().st_size
    return sizes


def check_bundle(out_dir: Path, max_file: int = 25 * 1024 * 1024, max_total: int = 50_000_000) -> list[str]:
    """Size problems of the bundle; an empty list means OK."""
    problems = []
    total = 0
    for path in sorted(Path(out_dir).glob("*.parquet")):
        size = path.stat().st_size
        total += size
        if size > max_file:
            problems.append(f"{path.name} exceeds {max_file} bytes ({size})")
    if total > max_total:
        problems.append(f"bundle exceeds {max_total} bytes ({total})")
    return problems


def write_manifest(out_dir: Path, months: list[str], rows_raw: int, sizes: dict[str, int], rows: dict[str, int],
                   unmatched: dict, label_classes: dict[str, int] | None = None) -> None:
    manifest = {
        "built_at": dt.datetime.now().isoformat(timespec="seconds"),
        "months": months,
        "rows_raw": rows_raw,
        "tables": {name: {"rows": rows[name], "bytes": sizes[name]} for name in sizes},
        "unmatched_stations": unmatched,
        "label_classes": label_classes or {},
    }
    (Path(out_dir) / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                                 encoding="utf-8")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m etl.build", description=__doc__.splitlines()[0])
    p.add_argument("--raw", type=Path, required=True)
    p.add_argument("--changes", type=Path, required=True)
    p.add_argument("--stations", type=Path, required=True)
    p.add_argument("--interim", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--months", nargs=2, metavar=("FIRST", "LAST"), required=True)
    p.add_argument("--skip-interim", action="store_true", help="reuse existing interim files")
    p.add_argument("--sample-per-month", type=int, default=50_000)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    months = month_range(*args.months)
    years = sorted({int(m[:4]) for m in months})
    raw = {m: args.raw / f"data-{m}.parquet" for m in months}
    changes = {m: args.changes / f"data-{m}.parquet" for m in months}
    interim = {m: args.interim / f"stops-{m}.parquet" for m in months}
    missing = [str(p) for p in [*raw.values(), *changes.values(), args.stations] if not p.exists()]
    if missing:
        print("missing inputs:\n  " + "\n  ".join(missing), file=sys.stderr)
        return 1

    nat_holidays = holiday_dates(years)
    for m in months:
        if args.skip_interim and interim[m].exists():
            print(f"{m}: interim exists, skipped", flush=True)
            continue
        t0 = time.time()
        n = build_interim(raw[m], changes[m], interim[m], m, nat_holidays)
        print(f"{m}: {n:,} rows ({time.time() - t0:.0f} s)", flush=True)

    # Tasks 3 and 4 read one quoted glob, so the interim folder must hold exactly these months.
    extra = sorted(set(args.interim.glob("stops-*.parquet")) - set(interim.values()))
    if extra:
        print("interim folder holds other months, move them away:\n  " + "\n  ".join(map(str, extra)),
              file=sys.stderr)
        return 1
    files = (args.interim / "stops-*.parquet").as_posix()
    stations = build_stations(files, load_station_index(args.stations))
    con = connect(args.interim / "tmp")
    ag.register(con, files, stations, holiday_table(years))

    tables = assemble_tables(con, stations, months, list(changes.values()), args.sample_per_month)
    label_classes = dict(con.sql("select label_class, count(*) from interim group by 1 order by 1").fetchall())
    con.close()

    sizes = write_bundle(tables, args.out)
    rows = {name: len(df) for name, df in tables.items()}
    for name in tables:
        print(f"{name:30s} {rows[name]:>10,} rows {sizes[name] / 1e6:>8.2f} MB")
    print(f"{'total':30s} {'':>15s} {sum(sizes.values()) / 1e6:>8.2f} MB")

    rows_raw = sum(pq.ParquetFile(p).metadata.num_rows for p in raw.values())
    unmatched = stations[~stations["matched"]]
    write_manifest(args.out, months, rows_raw, sizes, rows,
                   {"count": int(len(unmatched)), "stops": int(unmatched["n_stops"].sum())},
                   {k: int(v) for k, v in label_classes.items()})

    problems = check_bundle(args.out)
    print("check_bundle: " + ("OK" if not problems else "; ".join(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
