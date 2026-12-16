"""
What was the market doing when prices were high? Joins prices to national
generation by fuel.

These are associations, not proof of cause. Expensive gas and coal plants
run when cheaper supply is short, and they also run *because* prices are
high. The comparisons are built to be fair:

* **Seasonal:** monthly average price against monthly fuel shares.
* **Spikes:** each spike period compared with *ordinary periods at the same
  hour of day*, so the normal morning and evening peaks don't distort the
  comparison.
"""

from __future__ import annotations

import pandas as pd

from src import config

MIX_COLUMNS = ["total_mw", "hydro_mw", "wind_mw", "geothermal_mw", "thermal_mw",
               "hydro_share", "wind_share", "thermal_share"]


def join_prices_generation(spread: pd.DataFrame, generation: pd.DataFrame) -> pd.DataFrame:
    """One row per trading period: both node prices plus the national generation mix."""
    gen = generation[["trading_date", "trading_period", *MIX_COLUMNS]]
    merged = spread.merge(gen, on=["trading_date", "trading_period"], how="left", validate="one_to_one")
    missing = merged["total_mw"].isna().sum()
    if missing:
        raise ValueError(f"{missing} trading periods have prices but no generation data")
    return merged


def monthly_drivers(joined: pd.DataFrame) -> pd.DataFrame:
    """Monthly average prices next to each fuel's share of the month's generation.

    Shares are energy-weighted (fuel output ÷ total output over the month),
    so a busy evening counts for more than a quiet night.
    """
    g = joined.groupby("month")
    out = pd.DataFrame({
        "ben_avg_price": g["BEN2201"].mean(),
        "ota_avg_price": g["OTA2201"].mean(),
        "avg_total_mw": g["total_mw"].mean(),
        "hydro_share": g["hydro_mw"].sum() / g["total_mw"].sum(),
        "wind_share": g["wind_mw"].sum() / g["total_mw"].sum(),
        "thermal_share": g["thermal_mw"].sum() / g["total_mw"].sum(),
    })
    return out.reset_index().round(3)


def monthly_correlations(monthly: pd.DataFrame) -> pd.DataFrame:
    """Correlation of the monthly average price (both nodes) with each fuel share."""
    price = (monthly["ben_avg_price"] + monthly["ota_avg_price"]) / 2
    rows = [{"measure": col, "correlation_with_monthly_price": round(price.corr(monthly[col]), 2)}
            for col in ["hydro_share", "thermal_share", "wind_share", "avg_total_mw"]]
    return pd.DataFrame(rows)


def spike_conditions(joined: pd.DataFrame, threshold: float = config.SPIKE_THRESHOLD) -> pd.DataFrame:
    """Generation mix in spike periods compared with ordinary periods at the same hour.

    A period counts as a spike if either node is at or above ``threshold``.
    Returns, for each measure, the average in spike periods, the average of
    the same-hour ordinary baseline, and the difference.
    """
    is_spike = (joined["OTA2201"] >= threshold) | (joined["BEN2201"] >= threshold)
    baseline_by_hour = joined[~is_spike].groupby("hour")[MIX_COLUMNS].median()
    spikes = joined[is_spike]
    if spikes.empty:
        return pd.DataFrame(columns=["measure", "spike_avg", "same_hour_normal", "difference"])
    same_hour = baseline_by_hour.loc[spikes["hour"]].reset_index(drop=True)
    rows = []
    for col in MIX_COLUMNS:
        spike_avg = spikes[col].mean()
        normal_avg = same_hour[col].mean()
        rows.append({"measure": col, "spike_avg": spike_avg, "same_hour_normal": normal_avg,
                     "difference": spike_avg - normal_avg})
    out = pd.DataFrame(rows)
    out.attrs["spike_periods"] = int(is_spike.sum())
    return out.round(3)


def event_conditions(events: pd.DataFrame, joined: pd.DataFrame) -> pd.DataFrame:
    """For each spike event, the generation mix at its peak period and the price at the other node."""
    rows = []
    for event in events.itertuples():
        window = joined[(joined["period_start_nz"] >= event.start_nz) & (joined["period_start_nz"] < event.end_nz)]
        peak = window.loc[window[event.node].idxmax()]
        other = "BEN2201" if event.node == "OTA2201" else "OTA2201"
        rows.append({
            "event_id": event.event_id, "node": event.node, "start_nz": event.start_nz,
            "peak_price": event.peak_price, "other_node_price": peak[other],
            "total_mw": peak["total_mw"], "wind_mw": peak["wind_mw"],
            "thermal_mw": peak["thermal_mw"], "hydro_mw": peak["hydro_mw"],
            "likely_local_constraint": event.peak_price > 2 * peak[other] and peak[other] < config.SPIKE_THRESHOLD,
        })
    out = pd.DataFrame(rows)
    numeric = out.select_dtypes("number").columns
    out[numeric] = out[numeric].round(1)
    return out
