import json
import pandas as pd
from etl.build import check_bundle, write_bundle, write_manifest

def test_write_and_check_bundle(tmp_path):
    sizes = write_bundle({"t1": pd.DataFrame({"a": range(1000)})}, tmp_path)
    assert (tmp_path / "t1.parquet").exists() and sizes["t1"] > 0
    assert check_bundle(tmp_path) == []
    assert check_bundle(tmp_path, max_file=10) == [f"t1.parquet exceeds 10 bytes ({sizes['t1']})"]

def test_manifest(tmp_path):
    write_manifest(tmp_path, ["2025-11", "2025-12"], 10, {"t1": 5}, {"t1": 3}, {"count": 1, "stops": 2})
    m = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert m["months"] == ["2025-11", "2025-12"] and m["tables"]["t1"] == {"rows": 3, "bytes": 5}
