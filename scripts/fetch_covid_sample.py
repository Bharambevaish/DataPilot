"""
Rebuild data/samples/covid_daily_reports.csv from the original source.

    python scripts/fetch_covid_sample.py

The file is committed, so you do not need to run this. It exists so the
dataset's provenance is checkable: anyone can re-run it and get the same file
from the published source.

WHERE THE DATA COMES FROM
-------------------------
Johns Hopkins University CSSE COVID-19 repository, the daily reports:
https://github.com/CSSEGISandData/COVID-19/tree/master/csse_covid_19_data/csse_covid_19_daily_reports

One CSV per day. This script takes the 60 days from 2020-01-22 to 2020-03-21,
which is the stretch before CSSE changed the column layout (on 2020-03-22 the
files gain FIPS/Admin2 and rename Province/State to Province_State).

WHAT THIS SCRIPT DOES AND DOES NOT DO
-------------------------------------
It concatenates the files and adds one column, `Report Date`, taken from the
filename -- without it you cannot tell which day a row belongs to, because
`Last Update` is unreliable.

It does NOT clean anything, and it does not dirty anything either. Every value
is exactly as published. That matters: the mess in this file is real mess from
a real dataset, which is the whole point of using it as a hard test.

THE MESS THAT IS GENUINELY IN THERE
-----------------------------------
* Missing values: no province on 37.8% of rows, no coordinates on 43.9%,
  no death count on 4.4%, no confirmed count on 0.3%.
* The same country under several names, because CSSE renamed things as the
  outbreak went on:
      China / Mainland China
      South Korea / Republic of Korea / Korea, South
      Iran / Iran (Islamic Republic of)
      Taiwan / Taiwan* / Taipei and environs
      Hong Kong / Hong Kong SAR, Russia / Russian Federation,
      Vietnam / Viet Nam, Czechia / Czech Republic
  218 distinct country values for far fewer actual countries.
* Six different date formats in `Last Update`, e.g. 2020-03-01T10:13:19
  alongside 3/11/20 20:00 and 2/2/2020 5:43.
* The counts are CUMULATIVE per day, not daily new cases. Summing `confirmed`
  across dates is a very easy mistake that inflates the answer about 60-fold.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

BASE_URL = (
    "https://raw.githubusercontent.com/CSSEGISandData/COVID-19/master/"
    "csse_covid_19_data/csse_covid_19_daily_reports"
)
FIRST_DAY = date(2020, 1, 22)
LAST_DAY = date(2020, 3, 21)      # 2020-03-22 is where the layout changes

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = PROJECT_ROOT / "data" / "samples" / "covid_daily_reports.csv"

COLUMNS = ["Province/State", "Country/Region", "Last Update",
           "Confirmed", "Deaths", "Recovered", "Latitude", "Longitude"]


def main() -> int:
    frames: list[pd.DataFrame] = []
    day = FIRST_DAY
    failed: list[str] = []

    while day <= LAST_DAY:
        name = day.strftime("%m-%d-%Y")
        url = f"{BASE_URL}/{name}.csv"
        try:
            # dtype=str so pandas cannot silently reformat anything on the way in.
            frame = pd.read_csv(url, dtype=str, keep_default_na=False,
                                na_values=[""], encoding="utf-8-sig")
        except Exception as error:                      # noqa: BLE001
            failed.append(f"{name}: {error}")
            day += timedelta(days=1)
            continue

        frame.columns = [c.strip() for c in frame.columns]
        if "FIPS" in frame.columns:                     # the newer layout
            failed.append(f"{name}: unexpected new column layout, skipped")
            day += timedelta(days=1)
            continue

        for missing in ("Latitude", "Longitude"):       # absent before March
            if missing not in frame.columns:
                frame[missing] = pd.NA

        frame = frame[COLUMNS]
        frame.insert(0, "Report Date", day.strftime("%Y-%m-%d"))
        frames.append(frame)
        print(f"  {name}: {len(frame):>4} rows")
        day += timedelta(days=1)

    if not frames:
        print("Nothing downloaded. Check your internet connection.")
        return 1

    combined = pd.concat(frames, ignore_index=True)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(OUT_PATH, index=False)

    print(f"\nWrote {OUT_PATH.relative_to(PROJECT_ROOT)}")
    print(f"  {len(frames)} daily files, {len(combined):,} rows, "
          f"{OUT_PATH.stat().st_size / 1e6:.2f} MB")
    print(f"  distinct country values: {combined['Country/Region'].nunique()}")
    print(f"  rows with no province:   {combined['Province/State'].isna().sum():,}")
    if failed:
        print(f"\n{len(failed)} file(s) skipped:")
        for line in failed[:5]:
            print("  ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
