"""Small synthetic Electricity Authority files, so tests run without downloads."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import config


def periods_in_day(date: str) -> int:
    day = pd.Timestamp(date)
    start = day.tz_localize(config.NZ_TZ)
    end = (day + pd.Timedelta(days=1)).tz_localize(config.NZ_TZ)
    return int((end - start).total_seconds() // 1800)


def price_rows(dates, price_fn=lambda node, date, tp: 100.0 + tp + (10 if node == "OTA2201" else 0),
               nodes=("BEN2201", "OTA2201", "HAY2201")):
    rows = []
    for date in dates:
        for tp in range(1, periods_in_day(date) + 1):
            for node in nodes:
                rows.append({"TradingDate": date, "TradingPeriod": tp, "PointOfConnection": node,
                             "DollarsPerMegawattHour": price_fn(node, date, tp),
                             "PublishDateTime": "2026-01-01T00:00:00"})
    return pd.DataFrame(rows)


def generation_rows(dates, fuels=(("Hydro", 2000), ("HYD", 500), ("Wind", 300), ("Gas", 400), ("Geo", 1000))):
    """One station per fuel code; ``mw`` average output, stored as kWh per half hour."""
    rows = []
    for date in dates:
        n = periods_in_day(date)
        for i, (fuel, mw) in enumerate(fuels):
            row = {"Site_Code": f"S{i}", "POC_Code": f"P{i}", "Nwk_Code": "N", "Gen_Code": f"G{i}",
                   "Fuel_Code": fuel, "Tech_Code": "X", "Trading_Date": date}
            for tp in range(1, 51):
                row[f"TP{tp}"] = mw * 1000 * 0.5 if tp <= n else (0.0 if tp <= 48 else np.nan)
            rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture
def raw_dirs(tmp_path: Path):
    """Raw price and generation folders covering six days, including both daylight-saving days."""
    prices_dir = tmp_path / "raw" / "prices"
    gen_dir = tmp_path / "raw" / "generation"
    prices_dir.mkdir(parents=True)
    gen_dir.mkdir(parents=True)
    april = ["2025-04-05", "2025-04-06"]
    september = ["2025-09-27", "2025-09-28"]
    price_rows(april).to_csv(prices_dir / "202504_FinalEnergyPrices.csv", index=False)
    price_rows(september).to_csv(prices_dir / "202509_FinalEnergyPrices.csv", index=False)
    generation_rows(april).to_csv(gen_dir / "202504_Generation_MD.csv", index=False)
    generation_rows(september).to_csv(gen_dir / "202509_Generation_MD.csv", index=False)
    december = ["2025-12-01", "2025-12-02"]  # the model is tested on November-December
    price_rows(december).to_csv(prices_dir / "202512_FinalEnergyPrices.csv", index=False)
    generation_rows(december).to_csv(gen_dir / "202512_Generation_MD.csv", index=False)
    return prices_dir, gen_dir


def make_prices(values_by_node: dict[str, list[float]], start_date: str = "2025-03-01") -> pd.DataFrame:
    """A clean ``prices`` table (as produced by ``prepare.load_prices``) from plain price lists."""
    from src.prepare import add_time_columns

    frames = []
    for node, values in values_by_node.items():
        n = len(values)
        dates, periods = [], []
        day = pd.Timestamp(start_date)
        tp = 1
        for _ in range(n):
            dates.append(day.strftime("%Y-%m-%d"))
            periods.append(tp)
            tp += 1
            if tp > periods_in_day(day.strftime("%Y-%m-%d")):
                day += pd.Timedelta(days=1)
                tp = 1
        frames.append(pd.DataFrame({"node": node, "trading_date": dates, "trading_period": periods,
                                    "price": values}))
    return add_time_columns(pd.concat(frames, ignore_index=True))
