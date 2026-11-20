"""Schema check for the raw monthly files and their change files.

Usage: python -m etl.schema [--change] <parquet>...
Prints one line per file and exits 1 if any file misses a column or has a wrong type.
Extra columns are allowed and ignored.
"""
import sys
from pathlib import Path

import duckdb

# The 23 columns of data/raw/monthly_processed_data/data-YYYY-MM.parquet (DuckDB types).
EXPECTED_COLUMNS: dict[str, str] = {
    "station_name": "VARCHAR",
    "xml_station_name": "VARCHAR",
    "eva": "VARCHAR",
    "train_number": "VARCHAR",
    "line_number": "VARCHAR",
    "final_destination_station": "VARCHAR",
    "delay_in_min": "INTEGER",
    "time": "TIMESTAMP_NS",
    "arrival_is_canceled": "BOOLEAN",
    "departure_is_canceled": "BOOLEAN",
    "train_type": "VARCHAR",
    "is_additional_stop": "BOOLEAN",
    "is_replacement_train": "BOOLEAN",
    "replaced_train_type": "VARCHAR",
    "replaced_train_number": "VARCHAR",
    "has_plan_record": "BOOLEAN",
    "train_line_ride_id": "VARCHAR",
    "train_line_station_num": "INTEGER",
    "arrival_planned_time": "TIMESTAMP_NS",
    "arrival_change_time": "TIMESTAMP_NS",
    "departure_planned_time": "TIMESTAMP_NS",
    "departure_change_time": "TIMESTAMP_NS",
    "id": "VARCHAR",
}

# Only the change-file columns the label port reads (notebook 03, PASSES and the newest snapshot).
# The real change files have 41 columns.
EXPECTED_CHANGE_COLUMNS: dict[str, str] = {
    "id": "VARCHAR",
    "snapshot_timestamp": "TIMESTAMP_NS",  # UTC
    "arrival_change_time": "TIMESTAMP_NS",
    "arrival_cancellation_time": "TIMESTAMP_NS",
    "departure_change_time": "TIMESTAMP_NS",
    "departure_cancellation_time": "TIMESTAMP_NS",
    "arrival_planned_status": "VARCHAR",
    "arrival_change_status": "VARCHAR",
    "departure_planned_status": "VARCHAR",
    "departure_change_status": "VARCHAR",
    "train_label_type": "VARCHAR",
    "replaced_train_type": "VARCHAR",
    "replaced_train_number": "VARCHAR",
    "replaced_train_label_type": "VARCHAR",
    "replaced_train_owner": "VARCHAR",
    "replaced_train_filter_flags": "VARCHAR",
}


def check_schema(path: Path, expected: dict[str, str] = EXPECTED_COLUMNS) -> list[str]:
    """Return the problems of one parquet file; an empty list means the schema is OK."""
    rows = duckdb.sql(f"describe select * from '{Path(path).as_posix()}'").fetchall()
    actual = {name: col_type for name, col_type, *_ in rows}
    problems = []
    for col, want in expected.items():
        if col not in actual:
            problems.append(f"missing: {col}")
        elif actual[col] != want:
            problems.append(f"type: {col} expected {want} got {actual[col]}")
    return problems


def main(argv: list[str]) -> int:
    expected = EXPECTED_COLUMNS
    if argv and argv[0] == "--change":
        expected, argv = EXPECTED_CHANGE_COLUMNS, argv[1:]
    if not argv:
        print("usage: python -m etl.schema [--change] <parquet>...", file=sys.stderr)
        return 2
    failed = False
    for arg in argv:
        problems = check_schema(Path(arg), expected)
        failed |= bool(problems)
        print(f"{arg}: {'OK' if not problems else '; '.join(problems)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
