import pandas as pd
from etl.stations import build_stations, load_station_index
from etl.transform import build_interim, holiday_dates

def test_index_has_additional_ids(stations_ndjson):
    idx = load_station_index(stations_ndjson)
    assert set(idx.eva_key) == {8011162, 8089028, 8000284}
    assert idx.set_index("eva_key").loc[8089028, "lat"] == 52.503037
    assert idx.set_index("eva_key").loc[8089028, "station_id"] == "8011162"

def test_eva_join_uses_id_and_additional_ids(raw_month, raw_change, stations_ndjson, tmp_path):
    build_interim(raw_month, raw_change, tmp_path / "stops-2026-01.parquet", "2026-01", holiday_dates([2026]))
    st = build_stations((tmp_path / "stops-*.parquet").as_posix(), load_station_index(stations_ndjson))
    by = st.set_index("eva")
    assert by.loc["08089028", "matched"] and by.loc["08089028", "lat"] == 52.503037
    assert by.loc["08000284", "category"] == 1 and by.loc["08000284", "federal_state"] == "Bayern"
    assert not by.loc["08099999", "matched"] and pd.isna(by.loc["08099999", "lat"])
    assert by.loc["08089028", "station_id"] == "8011162" and by.loc["08099999", "station_id"] == "08099999"
    assert by.loc["08000284", "is_major"] and by.loc["08089028", "is_major"] and not by.loc["08099999", "is_major"]
    assert st.eva.str.len().eq(8).all()
