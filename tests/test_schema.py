from etl.schema import EXPECTED_COLUMNS, check_schema


def test_expected_columns_count():
    assert len(EXPECTED_COLUMNS) == 23
    assert EXPECTED_COLUMNS["delay_in_min"] == "INTEGER"
    assert EXPECTED_COLUMNS["arrival_planned_time"] == "TIMESTAMP_NS"


def test_fixture_passes_schema_check(raw_month, raw_change):
    from etl.schema import EXPECTED_CHANGE_COLUMNS
    assert check_schema(raw_month) == []
    assert check_schema(raw_change, EXPECTED_CHANGE_COLUMNS) == []


def test_missing_column_is_reported(raw_month, tmp_path):
    import duckdb
    broken = tmp_path / "broken.parquet"
    duckdb.sql(f"copy (select * exclude (eva) from '{raw_month.as_posix()}') to '{broken.as_posix()}'")
    assert "missing: eva" in check_schema(broken)
