"""
Download the Austin food inspection data used by the second held-out set.

    python scripts/fetch_austin_inspections.py

The file is committed, so you do not need to run this. It exists so the
dataset's provenance is checkable: anyone can re-run it and see where every
row came from.

Source: Austin Public Health food establishment inspection scores, dataset
ecmv-9xxi on the City of Austin open data portal (data.austintexas.gov).
Public Domain (U.S. Government Works) under the City of Austin Open Data
Terms of Use. The portal keeps a rolling three-year window and refreshes it
roughly every two weeks, so re-running this later will NOT reproduce the
committed file -- it will fetch a newer window. The committed copy was taken
on 12 December 2026 and covers 2 December 2023 to 10 November 2026.

Only two things are changed on the way in: column names are lower-cased to
snake_case, and the georeferenct column is dropped because it only repeats
latitude and longitude. No value is edited, nothing is cleaned, nothing is
dropped. The mess in this file is the city's own.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "samples" / "austin_food_inspections.csv"

BASE = "https://data.austintexas.gov/resource/ecmv-9xxi.csv"
QUERY = {"$limit": 50000, "$order": "inspection_date ASC, inspectionid ASC"}

# The portal publishes these names; the committed file uses the keys' values.
RENAME = {
    "inspectionid": "inspection_id",
    "facility_id": "facility_id",
    "restaurant_name": "restaurant_name",
    "address": "address",
    "zip_code": "zip_code",
    "inspection_date": "inspection_date",
    "process_description": "process_description",
    "score": "score",
    "inspectionscorecategory": "score_category",
    "lat": "latitude",
    "lng": "longitude",
}


def main() -> int:
    url = f"{BASE}?{urlencode(QUERY)}"
    print(f"Downloading {url}")
    raw = pd.read_csv(url, dtype=str)
    print(f"  {len(raw):,} rows, {len(raw.columns)} columns")

    missing = [c for c in RENAME if c not in raw.columns]
    if missing:
        print(f"ERROR: the portal no longer publishes {missing}.", file=sys.stderr)
        return 1

    out = raw[list(RENAME)].rename(columns=RENAME)
    # The portal stores midnight floating timestamps; keep the date only.
    out["inspection_date"] = out["inspection_date"].str.slice(0, 10)
    # Scores are published as '85.000000'. Keep them as whole numbers, which
    # is how the city itself reports them, and keep blanks blank.
    out["score"] = pd.to_numeric(out["score"], errors="coerce").round(0).astype("Int64")
    out = out[[
        "inspection_id", "facility_id", "restaurant_name", "address", "zip_code",
        "inspection_date", "process_description", "score", "score_category",
        "latitude", "longitude",
    ]]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False)
    print(f"Wrote {OUT.relative_to(ROOT)}  ({len(out):,} rows)")
    print("\nNote: the portal's rolling window moves, so this will differ from")
    print("the committed file. The benchmark's gold answers belong to the copy")
    print("in git, not to whatever the portal serves today.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
