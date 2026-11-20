"""Station table: interim stop counts joined with db-stations 5.0.2 coordinates.

EVA numbers in the DB data are 8-character strings with a leading zero (08011160);
db-stations ids are 7 digits without it. Some stations are only reachable through
`additionalIds` (Berlin Ostkreuz 08089028 -> id 8011162), so both are indexed.
"""
from pathlib import Path

import duckdb
import pandas as pd


def load_station_index(ndjson_path: Path) -> pd.DataFrame:
    """One row per db-stations id and per additional id: eva_key, name, lat, lon, category, federal_state.

    Duplicate keys keep the first: main ids win over additional ids, then file order.
    """
    path = Path(ndjson_path).as_posix()
    df = duckdb.sql(f"""
    with s as (
        select row_number() over () as rn, id, additionalIds, name, location, category, federalState
        from read_ndjson('{path}', maximum_object_size = 4000000)),
    keys as (
        select cast(id as bigint) as eva_key, 0 as prio, rn, * exclude (rn, id, additionalIds) from s
        union all
        select cast(unnest(additionalIds) as bigint), 1, rn, * exclude (rn, id, additionalIds) from s)
    select eva_key, name, location.latitude as lat, location.longitude as lon,
           category::tinyint as category, federalState as federal_state
    from keys
    qualify row_number() over (partition by eva_key order by prio, rn) = 1
    order by eva_key
    """).df()
    df["category"] = df["category"].astype("Int8")
    return df


def build_stations(interim_glob: str, index: pd.DataFrame, n_major: int = 100) -> pd.DataFrame:
    """The `stations` bundle table over interim rows without class R1.

    name is the most frequent station_name in the data; is_major marks the top n_major
    stations by n_stops; matched says whether db-stations knows the EVA.
    """
    con = duckdb.connect()
    con.register("station_index", index)
    df = con.sql(f"""
    with s as (
        select eva, mode(station_name) as name, count(*) as n_stops
        from read_parquet('{interim_glob}')
        where label_class <> 'R1'
        group by eva),
    r as (
        select *, row_number() over (order by n_stops desc, eva) <= {int(n_major)} as is_major from s)
    select r.eva, r.name, i.lat, i.lon, i.category, i.federal_state, r.n_stops, r.is_major,
           i.eva_key is not null as matched
    from r left join station_index i on try_cast(r.eva as bigint) = i.eva_key
    order by r.n_stops desc, r.eva
    """).df()
    con.close()
    df["category"] = df["category"].astype("Int8")
    return df
