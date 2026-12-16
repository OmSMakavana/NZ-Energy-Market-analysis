"""
Turn the raw Electricity Authority files into clean, analysis-ready tables.

**Trading periods and real time.** NZ prices are set for half-hour *trading
periods*, numbered from 1 starting at midnight NZ time. Most days have 48.
The day daylight saving ends has 50 (one hour happens twice) and the day it
starts has 46 (one hour is skipped). Period ``p`` therefore starts
``(p - 1) × 30`` minutes of *elapsed* time after local midnight. Converting
through UTC gives the correct clock time on every day, including those two.
(The original version dropped periods 49–50, which shifted every hour after
2 am on both changeover days.)

Outputs:

* ``prices``: one row per node and trading period, with UTC and NZ timestamps;
* ``generation``: national metered generation per trading period, by fuel, in MW.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src import config

PRICE_COLUMNS = ["TradingDate", "TradingPeriod", "PointOfConnection", "DollarsPerMegawattHour"]

#: The generation files label some fuels in two ways (e.g. ``Hydro`` and ``HYD``).
FUEL_GROUPS = {
    "Hydro": "Hydro", "HYD": "Hydro",
    "Geo": "Geothermal", "GEO": "Geothermal",
    "Wind": "Wind",
    "Gas": "Gas",
    "Coal": "Coal",
    "Diesel": "Diesel",
    "Solar": "Solar", "SOL": "Solar",
    "Wood": "Wood",
    "ELE": "Battery",
}
FUELS = ["Hydro", "Geothermal", "Wind", "Gas", "Coal", "Diesel", "Solar", "Wood", "Battery"]
THERMAL_FUELS = ["Gas", "Coal", "Diesel"]


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------


def period_start(trading_date: pd.Series, trading_period: pd.Series) -> pd.Series:
    """UTC start time of each trading period (handles 46- and 50-period days)."""
    midnight_nz = pd.to_datetime(trading_date).dt.tz_localize(config.NZ_TZ)  # midnight is never ambiguous in NZ
    return midnight_nz.dt.tz_convert("UTC") + pd.to_timedelta((trading_period.astype(int) - 1) * 30, unit="min")


def add_time_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add UTC and NZ start times plus calendar fields used in the analysis."""
    df = df.copy()
    start_utc = period_start(df["trading_date"], df["trading_period"])
    start_nz = start_utc.dt.tz_convert(config.NZ_TZ)
    df["period_start_utc"] = start_utc
    df["period_start_nz"] = start_nz
    df["hour"] = start_nz.dt.hour
    df["month"] = pd.to_datetime(df["trading_date"]).dt.month
    df["day_of_week"] = pd.to_datetime(df["trading_date"]).dt.day_name()
    df["is_weekend"] = pd.to_datetime(df["trading_date"]).dt.day_of_week >= 5
    return df


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------


def load_prices(raw_dir: Path = config.RAW_PRICES_DIR, nodes=tuple(config.NODES), year: int | None = config.YEAR) -> pd.DataFrame:
    """Read every raw price file, keep ``nodes`` and ``year`` (``None`` keeps every year), and add timestamps.

    Monthly and daily files can overlap; exact duplicate rows are dropped, and
    a conflicting duplicate (same node and period, different price) raises.
    """
    files = sorted(Path(raw_dir).glob("*_FinalEnergyPrices*.csv"))
    if not files:
        raise FileNotFoundError(f"No price files in {raw_dir}. Run: python -m src.download")
    frames = []
    for path in files:
        df = pd.read_csv(path, usecols=PRICE_COLUMNS, dtype={"PointOfConnection": str})
        frames.append(df[df["PointOfConnection"].isin(nodes)])
    raw = pd.concat(frames, ignore_index=True).drop_duplicates()

    prices = raw.rename(columns={
        "TradingDate": "trading_date", "TradingPeriod": "trading_period",
        "PointOfConnection": "node", "DollarsPerMegawattHour": "price",
    })
    if year is not None:
        prices = prices[pd.to_datetime(prices["trading_date"]).dt.year == year]
    key = ["node", "trading_date", "trading_period"]
    if prices.duplicated(key).any():
        dupes = prices[prices.duplicated(key, keep=False)].head()
        raise ValueError(f"Conflicting prices for the same node and period:\n{dupes}")
    prices = add_time_columns(prices.sort_values(key).reset_index(drop=True))
    return prices[["node", "trading_date", "trading_period", "period_start_utc", "period_start_nz",
                   "hour", "month", "day_of_week", "is_weekend", "price"]]


def check_prices(prices: pd.DataFrame, year: int = config.YEAR) -> dict:
    """Completeness checks. Returns a dict; nothing is changed or dropped."""
    per_day = prices.groupby(["node", "trading_date"]).size()
    all_days = pd.date_range(f"{year}-01-01", f"{year}-12-31").strftime("%Y-%m-%d")
    unusual = per_day[per_day != 48].reset_index(name="periods")
    return {
        "rows": len(prices),
        "rows_per_node": prices.groupby("node").size().to_dict(),
        "days_per_node": prices.groupby("node")["trading_date"].nunique().to_dict(),
        "missing_days": sorted(set(all_days) - set(prices["trading_date"])),
        "days_not_48_periods": unusual.drop_duplicates("trading_date")[["trading_date", "periods"]].values.tolist(),
        "negative_prices": int((prices["price"] < 0).sum()),
        "duplicate_utc_times": int(prices.duplicated(["node", "period_start_utc"]).sum()),
    }


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def load_generation(raw_dir: Path = config.RAW_GENERATION_DIR, year: int = config.YEAR) -> pd.DataFrame:
    """National metered generation per trading period, by fuel, as average MW.

    The source gives kWh per trading period for each power station. Average
    MW over a half hour is ``kWh / 1000 × 2``.
    """
    files = sorted(Path(raw_dir).glob("*_Generation_MD.csv"))
    if not files:
        raise FileNotFoundError(f"No generation files in {raw_dir}. Run: python -m src.download")
    parts = []
    for path in files:
        raw = pd.read_csv(path)
        tp_cols = [c for c in raw.columns if c.startswith("TP")]
        long = raw.melt(id_vars=["Trading_Date", "Fuel_Code"], value_vars=tp_cols,
                        var_name="tp", value_name="kwh").dropna(subset=["kwh"])
        long["trading_period"] = long["tp"].str[2:].astype(int)
        unknown = set(long["Fuel_Code"]) - set(FUEL_GROUPS)
        if unknown:
            raise ValueError(f"Unmapped fuel codes in {path.name}: {sorted(unknown)}")
        long["fuel"] = long["Fuel_Code"].map(FUEL_GROUPS)
        parts.append(long.groupby(["Trading_Date", "trading_period", "fuel"])["kwh"].sum())
    total = pd.concat(parts).groupby(level=[0, 1, 2]).sum()

    wide = (total.unstack("fuel", fill_value=0.0) / 1000 * 2).reindex(columns=FUELS, fill_value=0.0)
    wide = wide.reset_index().rename(columns={"Trading_Date": "trading_date"})
    wide = wide[pd.to_datetime(wide["trading_date"]).dt.year == year]
    # Drop periods that don't exist on that day (e.g. TP47–48 on the 46-period day) but appear as zeros.
    periods_in_day = _periods_in_day(wide["trading_date"])
    wide = wide[wide["trading_period"] <= periods_in_day].copy()

    wide.columns.name = None
    wide["total_mw"] = wide[FUELS].sum(axis=1)
    wide["thermal_mw"] = wide[THERMAL_FUELS].sum(axis=1)
    for col in ["Hydro", "Wind", "Geothermal"]:
        wide[f"{col.lower()}_share"] = wide[col] / wide["total_mw"]
    wide["thermal_share"] = wide["thermal_mw"] / wide["total_mw"]
    wide = add_time_columns(wide.sort_values(["trading_date", "trading_period"]).reset_index(drop=True))
    return wide.rename(columns={f: f"{f.lower()}_mw" for f in FUELS})


def _periods_in_day(trading_date: pd.Series) -> pd.Series:
    """Number of trading periods on each date: 46, 48 or 50 depending on daylight saving."""
    day = pd.to_datetime(trading_date)
    start = day.dt.tz_localize(config.NZ_TZ)
    end = (day + pd.Timedelta(days=1)).dt.tz_localize(config.NZ_TZ)
    return ((end - start).dt.total_seconds() // 1800).astype(int)


def save_processed(prices: pd.DataFrame, generation: pd.DataFrame, out_dir: Path = config.PROCESSED_DIR) -> list[Path]:
    """Write the cleaned tables as CSV (timestamps in ISO format, Unix line endings)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, df in (("prices_ben_ota_2025.csv", prices), ("generation_by_fuel_2025.csv", generation)):
        path = out_dir / name
        out = df.copy()
        for col in ("period_start_utc", "period_start_nz"):
            out[col] = out[col].map(lambda t: t.isoformat())
        out.round(4).to_csv(path, index=False, lineterminator="\n")
        paths.append(path)
    return paths
