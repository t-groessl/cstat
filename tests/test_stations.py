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


def test_station_name_ties_pick_alphabetically_first(tmp_path):
    names = {"08000001": ["Zeta", "Zeta", "Alpha", "Alpha"],      # tie -> Alpha
             "08000002": ["Mitte", "Beta", "Beta", "Alpha"],      # most frequent wins
             "08000003": ["Ypsilon", "Xanten", "Wedel", "Ulm"]}   # four-way tie -> Ulm
    rows = [(eva, n, "K") for eva, ns in names.items() for n in ns] + [("08000001", "Aaa", "R1")] * 3
    pd.DataFrame(rows, columns=["eva", "station_name", "label_class"]).to_parquet(tmp_path / "stops-x.parquet")
    st = build_stations((tmp_path / "stops-*.parquet").as_posix(), load_station_index_empty())
    assert st.set_index("eva").name.to_dict() == {"08000001": "Alpha", "08000002": "Beta", "08000003": "Ulm"}


def load_station_index_empty() -> pd.DataFrame:
    return pd.DataFrame({"eva_key": pd.Series([], dtype="int64"), "station_id": pd.Series([], dtype="str"),
                         "name": [], "lat": [], "lon": [], "category": pd.Series([], dtype="Int8"),
                         "federal_state": pd.Series([], dtype="str")})
