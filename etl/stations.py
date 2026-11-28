"""Station table: interim stop counts joined with db-stations 5.0.2 coordinates.

EVA numbers in the DB data are 8-character strings with a leading zero (08011160);
db-stations ids are 7 digits without it. Some stations are only reachable through
`additionalIds` (Berlin Ostkreuz 08089028 -> id 8011162), so both are indexed.
"""
from pathlib import Path

import duckdb
import pandas as pd

from etl.aggregate import most_frequent_sql


def load_station_index(ndjson_path: Path) -> pd.DataFrame:
    """One row per db-stations id and per additional id: eva_key, station_id, name, lat, lon, category, federal_state.

    station_id is the record's main id, so all EVAs of one physical station share it.
    Duplicate keys keep the first: main ids win over additional ids, then file order.
    """
    path = Path(ndjson_path).as_posix()
    df = duckdb.sql(f"""
    with s as (
        select row_number() over () as rn, id, additionalIds, name, location, category, federalState
        from read_ndjson('{path}', maximum_object_size = 4000000)),
    keys as (
        select cast(id as bigint) as eva_key, 0 as prio, rn, cast(id as varchar) as station_id, * exclude (rn, id, additionalIds) from s
        union all
        select cast(unnest(additionalIds) as bigint), 1, rn, cast(id as varchar), * exclude (rn, id, additionalIds) from s)
    select eva_key, station_id, name, location.latitude as lat, location.longitude as lon,
           category::tinyint as category, federalState as federal_state
    from keys
    qualify row_number() over (partition by eva_key order by prio, rn) = 1
    order by eva_key
    """).df()
    df["category"] = df["category"].astype("Int8")
    return df


def build_stations(interim_glob: str, index: pd.DataFrame) -> pd.DataFrame:
    """The `stations` bundle table over interim rows without class R1.

    name is the most frequent station_name in the data (ties: alphabetically first);
    station_id is the db-stations id (the EVA itself when unmatched); is_major marks
    DB station categories 1 and 2; matched says whether db-stations knows the EVA.
    """
    con = duckdb.connect()
    con.register("station_index", index)
    df = con.sql(f"""
    with r as (
        select eva, station_name from read_parquet('{interim_glob}') where label_class <> 'R1'),
    s as (
        select eva, count(*) as n_stops from r group by eva),
    nm as ({most_frequent_sql("r", "eva")})
    select s.eva, coalesce(i.station_id, s.eva) as station_id, nm.station_name as name, i.lat, i.lon, i.category,
           i.federal_state, s.n_stops, coalesce(i.category in (1, 2), false) as is_major,
           i.eva_key is not null as matched
    from s left join nm using (eva)
    left join station_index i on try_cast(s.eva as bigint) = i.eva_key
    order by s.n_stops desc, s.eva
    """).df()
    con.close()
    df["category"] = df["category"].astype("Int8")
    return df
